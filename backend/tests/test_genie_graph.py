import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor

from app import genie
from app.main import _claim_genie_approval, conn


def _conversation(user_id, email):
    conversation_id = str(uuid.uuid4())
    with conn() as db:
        db.execute(
            'INSERT INTO users VALUES(?,?,?,?,?,?,?,?,?,?)',
            (user_id, email, b'test', 'Graph Test', None, 'Bengaluru', 'veg', '[]', None, '2026-01-01T00:00:00+00:00'),
        )
        db.execute(
            'INSERT INTO agent_conversations VALUES(?,?,?,?,?)',
            (conversation_id, user_id, '{}', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'),
        )
    return conversation_id


def _cleanup(user_id, conversation_id):
    with conn() as db:
        db.execute('DELETE FROM agent_messages WHERE conversation_id=?', (conversation_id,))
        db.execute('DELETE FROM agent_conversations WHERE id=?', (conversation_id,))
        db.execute('DELETE FROM users WHERE id=?', (user_id,))


def test_graph_routes_tool_calls_and_executes_existing_dispatch(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'graph-' + uuid.uuid4().hex
    conversation_id = _conversation(user_id, user_id + '@example.test')
    plans = iter([
        {'route': 'tools', 'pending_tool_calls': [{'name': 'search_dishes', 'args': {'query': 'mutton biriyani'}}]},
        {'route': 'done', 'response': 'I found the available options.'},
    ])
    observed = []

    def fake_plan(state, config):
        return next(plans)

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        observed.append((name, args, user['id'], token))
        return ([{'id': 'D1', 'name': 'Mutton Biriyani', 'restaurant_id': 'R1', 'price': 220}], None)

    monkeypatch.setattr(genie, '_plan_turn', fake_plan)
    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    try:
        result = asyncio.run(genie.run_genie({
            'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []},
            'conversation_id': conversation_id,
            'message': 'Add mutton biriyani.',
            'token': 'user-scoped-token',
        }))
        assert result['response'] == 'I found the available options.'
        assert result['tool_events'][0]['tool'] == 'search_dishes'
        assert result['tool_events'][-1]['status'] == 'complete'
        assert result['recommended_dish']['name'] == 'Mutton Biriyani'
        assert observed == [('search_dishes', {'query': 'mutton biriyani'}, user_id, 'user-scoped-token')]
        assert 'token' not in result
    finally:
        _cleanup(user_id, conversation_id)


def test_graph_reloads_conversation_history_for_followup(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'history-' + uuid.uuid4().hex
    conversation_id = _conversation(user_id, user_id + '@example.test')
    with conn() as db:
        db.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)', ('m1-' + user_id, conversation_id, 'user', 'Show chicken options.', '[]', '2026-01-01T00:00:01+00:00'))
        db.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)', ('m2-' + user_id, conversation_id, 'assistant', 'I found chicken dishes.', '[]', '2026-01-01T00:00:02+00:00'))
    seen = {}

    def fake_plan(state, config):
        seen['history'] = state['history']
        return {'route': 'done', 'response': 'Would you like to add one?'}

    monkeypatch.setattr(genie, '_plan_turn', fake_plan)
    try:
        result = asyncio.run(genie.run_genie({
            'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []},
            'conversation_id': conversation_id,
            'message': 'Add it.',
            'token': 'token-a',
        }))
        assert [item['content'] for item in seen['history']] == ['Show chicken options.', 'I found chicken dishes.']
        assert result['response'] == 'Would you like to add one?'
    finally:
        _cleanup(user_id, conversation_id)


def test_conversation_history_is_scoped_to_its_owner():
    owner_id = 'owner-' + uuid.uuid4().hex
    other_id = 'other-' + uuid.uuid4().hex
    conversation_id = _conversation(owner_id, owner_id + '@example.test')
    with conn() as db:
        db.execute(
            'INSERT INTO users VALUES(?,?,?,?,?,?,?,?,?,?)',
            (other_id, other_id + '@example.test', b'test', 'Other User', None, 'Delhi', 'veg', '[]', None, '2026-01-01T00:00:00+00:00'),
        )
        db.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,?)', ('owned-' + owner_id, conversation_id, 'assistant', 'Owner-only context', '[]', '2026-01-01T00:00:01+00:00'))
    try:
        state = asyncio.run(genie._load_context({
            'user': {'id': other_id, 'city': 'Delhi', 'diet': 'veg', 'allergens': []},
            'conversation_id': conversation_id,
            'message': 'What did I ask?',
        }))
        assert state['history'] == []
        assert state.get('approval') is None
    finally:
        _cleanup(owner_id, conversation_id)
        with conn() as db:
            db.execute('DELETE FROM users WHERE id=?', (other_id,))


def test_order_approval_interrupt_recovers_from_persistent_checkpoint(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'hitl-' + uuid.uuid4().hex
    conversation_id = _conversation(user_id, user_id + '@example.test')
    preview = {
        'items': [{'id': 'D1', 'name': 'Masala Dosa', 'restaurant_id': 'R1', 'quantity': 2, 'line_total': 240}],
        'subtotal': 240.0, 'delivery_fee': 30.0, 'tax': 12.0, 'total': 282.0,
        'payment_method': 'COD', 'delivery_address': {'line1': '12 Test Road', 'area': 'Indiranagar', 'city': 'Bengaluru', 'pincode': '560038'},
    }
    place_calls = []

    def preview_plan(state, config):
        return {'route': 'tools', 'pending_tool_calls': [{'name': 'preview_order', 'args': {'payment_method': 'COD'}}]}

    async def dispatch(name, args, user, token, pending, explicit, constraints):
        if name == 'preview_order':
            return {'confirmation_id': 'c' * 32, 'preview': preview}, 'c' * 32
        if name == 'place_order':
            place_calls.append((user['id'], pending))
            return {'order_id': 'O-HITL', 'status': 'PLACED'}, None
        raise AssertionError(name)

    async def live_cart(name, args, token):
        assert name == 'view_cart'
        return {'items': preview['items'], 'subtotal': 240.0, 'delivery_fee': 30.0, 'tax': 12.0, 'total': 282.0}

    monkeypatch.setattr(genie, '_plan_turn', preview_plan)
    monkeypatch.setattr(genie, '_dispatch', dispatch)
    monkeypatch.setattr(genie, '_mcp_call', live_cart)
    try:
        first = asyncio.run(genie.run_genie({
            'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'veg', 'allergens': []},
            'conversation_id': conversation_id, 'message': 'COD', 'token': 'private-token',
        }))
        assert first.get('__interrupt__')
        assert first['approval']['status'] == 'WAITING_FOR_APPROVAL'
        assert first['approval']['preview'] == preview
        assert place_calls == []
        with conn() as db:
            checkpoint=db.execute('SELECT payload FROM agent_graph_checkpoints WHERE thread_id=?',(f'{user_id}:{conversation_id}',)).fetchone()
        assert checkpoint and b'private-token' not in bytes(checkpoint['payload'])

        # A fresh graph/saver instance must restore the interrupted checkpoint.
        monkeypatch.setattr(genie, '_GENIE_GRAPH', None)
        resumed = asyncio.run(genie.run_genie({
            'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'veg', 'allergens': []},
            'conversation_id': conversation_id, 'message': 'Approve this order', 'token': 'private-token',
        }, resume={
            'decision': 'approve', 'approval_id': first['approval']['approval_id'], 'user_id': user_id,
            'conversation_id': conversation_id, 'payment_method': 'COD', 'total': 282.0,
        }))
        assert resumed['approval']['status'] == 'ORDER_CONFIRMED'
        assert resumed['approval']['order_id'] == 'O-HITL'
        assert place_calls == [(user_id, 'c' * 32)]
    finally:
        _cleanup(user_id, conversation_id)
        with conn() as db:
            db.execute('DELETE FROM agent_graph_checkpoints WHERE thread_id=?', (f'{user_id}:{conversation_id}',))


def test_order_approval_rejection_and_binding_fail_closed(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'hitl-reject-' + uuid.uuid4().hex
    conversation_id = _conversation(user_id, user_id + '@example.test')
    place_calls = []

    def preview_plan(state, config):
        return {'route': 'tools', 'pending_tool_calls': [{'name': 'preview_order', 'args': {}}]}

    async def dispatch(name, args, user, token, pending, explicit, constraints):
        if name == 'preview_order':
            return {'confirmation_id': 'd' * 32, 'preview': {'items': [], 'subtotal': 0, 'delivery_fee': 0, 'tax': 0, 'total': 0, 'payment_method': 'DEMO_QR'}}, 'd' * 32
        place_calls.append(name)
        return {'order_id': 'should-not-exist'}, None

    monkeypatch.setattr(genie, '_plan_turn', preview_plan)
    monkeypatch.setattr(genie, '_dispatch', dispatch)
    try:
        base = {'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'veg', 'allergens': []}, 'conversation_id': conversation_id, 'message': 'Review order', 'token': 'token'}
        first = asyncio.run(genie.run_genie(base))
        approval_id = first['approval']['approval_id']
        rejected = asyncio.run(genie.run_genie({**base, 'message': 'Reject order'}, resume={
            'decision': 'reject', 'approval_id': approval_id, 'user_id': user_id, 'conversation_id': conversation_id,
            'payment_method': 'DEMO_QR', 'total': 0,
        }))
        assert rejected['approval']['status'] == 'REJECTED'
        assert 'Nothing was placed' in rejected['response']
        assert place_calls == []

        # A separate approval with mismatched binding must never reach the order node.
        monkeypatch.setattr(genie, '_GENIE_GRAPH', None)
        second = asyncio.run(genie.run_genie(base))
        invalid = asyncio.run(genie.run_genie({**base, 'message': 'Approve'}, resume={
            'decision': 'approve', 'approval_id': second['approval']['approval_id'], 'user_id': 'someone-else',
            'conversation_id': conversation_id, 'payment_method': 'DEMO_QR', 'total': 0,
        }))
        assert 'did not match' in invalid['response']
        assert place_calls == []
    finally:
        _cleanup(user_id, conversation_id)
        with conn() as db:
            db.execute('DELETE FROM agent_graph_checkpoints WHERE thread_id=?', (f'{user_id}:{conversation_id}',))


def test_approval_claim_is_one_shot_under_concurrent_requests():
    approval_id = uuid.uuid4().hex
    args = (approval_id, 'claim-user', 'claim-conversation', 'approve', '2026-01-01T00:00:00+00:00')
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: _claim_genie_approval(*args), range(8)))
        assert sum(results) == 1
    finally:
        with conn() as db:
            db.execute('DELETE FROM agent_approval_claims WHERE approval_id=?', (approval_id,))


def test_approved_order_revalidates_cart_and_amount_before_backend_call(monkeypatch):
    placed = []

    async def changed_cart(name, args, token):
        assert name == 'view_cart'
        return {'items': [{'id': 'D1', 'quantity': 1, 'line_total': 120}], 'subtotal': 120, 'delivery_fee': 30, 'tax': 6, 'total': 156}

    async def dispatch(*args, **kwargs):
        placed.append(args)
        return {'order_id': 'O-STALE'}, None

    monkeypatch.setattr(genie, '_mcp_call', changed_cart)
    monkeypatch.setattr(genie, '_dispatch', dispatch)
    result = asyncio.run(genie._place_approved_order({
        'user': {'id': 'revalidate-user', 'city': 'Bengaluru'}, 'conversation_id': 'revalidate-conversation',
        'pending_confirmation': 'e' * 32, 'constraints': {},
        'approval': {
            'status': 'APPROVED', 'approval_id': 'approval-1', 'user_id': 'revalidate-user',
            'conversation_id': 'revalidate-conversation', 'payment_method': 'COD',
            'preview': {'items': [{'id': 'D1', 'quantity': 2, 'line_total': 240}], 'subtotal': 240, 'delivery_fee': 30, 'tax': 12, 'total': 282, 'payment_method': 'COD'},
        },
    }))
    assert result['approval']['status'] == 'ORDER_FAILED'
    assert result['tool_events'][-1]['status'] == 'failed'
    assert placed == []


def test_approved_group_order_revalidates_shared_cart_and_places_once(monkeypatch):
    shared = {
        'items': [{'id': 'D-GROUP', 'quantity': 2, 'line_total': 240.0}],
        'subtotal': 240.0, 'delivery_fee': 30.0, 'tax': 12.0, 'total': 282.0,
    }
    calls = []

    async def live_group(name, args, token):
        calls.append(('read', name, args))
        assert name == 'group_order_summary'
        assert args == {'group_id': 'G-APPROVAL'}
        return shared

    async def dispatch(name, args, user, token, pending, explicit, constraints):
        calls.append(('place', name, user['id'], pending, explicit))
        assert name == 'place_order'
        return {'order_id': 'O-GROUP-HITL', 'status': 'PLACED'}, None

    monkeypatch.setattr(genie, '_mcp_call', live_group)
    monkeypatch.setattr(genie, '_dispatch', dispatch)
    result = asyncio.run(genie._place_approved_order({
        'user': {'id': 'group-owner', 'city': 'Bengaluru'},
        'conversation_id': 'group-conversation',
        'pending_confirmation': 'f' * 32,
        'constraints': {},
        'approval': {
            'status': 'APPROVED', 'approval_id': 'group-approval',
            'user_id': 'group-owner', 'conversation_id': 'group-conversation',
            'group_id': 'G-APPROVAL', 'payment_method': 'COD',
            'preview': {
                **shared,
                'items': [{'id': 'D-GROUP', 'quantity': 2, 'line_total': 240.0}],
                'payment_method': 'COD',
            },
        },
    }))
    assert result['approval']['status'] == 'ORDER_CONFIRMED'
    assert result['approval']['order_id'] == 'O-GROUP-HITL'
    assert calls == [
        ('read', 'group_order_summary', {'group_id': 'G-APPROVAL'}),
        ('place', 'place_order', 'group-owner', 'f' * 32, True),
    ]


def test_group_checkout_interrupt_approval_and_rejection_are_one_shot(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'group-hitl-' + uuid.uuid4().hex
    approved_conversation = _conversation(user_id, user_id + '@example.test')
    rejected_conversation = str(uuid.uuid4())
    with conn() as db:
        db.execute(
            'INSERT INTO agent_conversations VALUES(?,?,?,?,?)',
            (rejected_conversation, user_id, '{}', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'),
        )
    group_id = 'G-' + uuid.uuid4().hex
    preview = {
        'group_id': group_id,
        'items': [{'id': 'D-GROUP', 'name': 'Group Biryani', 'quantity': 2, 'line_total': 240.0}],
        'subtotal': 240.0, 'delivery_fee': 30.0, 'tax': 12.0, 'total': 282.0,
        'payment_method': 'COD',
        'delivery_address': {'line1': '12 Test Road', 'city': 'Bengaluru'},
    }
    placements = []

    def plan(state, config):
        return {'route': 'tools', 'pending_tool_calls': [{
            'name': 'preview_group_order', 'args': {'group_id': group_id, 'payment_method': 'COD'},
        }]}

    async def dispatch(name, args, user, token, pending, explicit, constraints):
        if name == 'preview_group_order':
            return {'confirmation_id': 'a' * 32, 'preview': preview}, 'a' * 32
        if name == 'place_order':
            placements.append((user['id'], pending))
            return {'order_id': 'O-GROUP-APPROVED', 'status': 'PLACED'}, None
        raise AssertionError(name)

    async def live_group(name, args, token):
        assert name == 'group_order_summary'
        assert args == {'group_id': group_id}
        return preview

    monkeypatch.setattr(genie, '_plan_turn', plan)
    monkeypatch.setattr(genie, '_dispatch', dispatch)
    monkeypatch.setattr(genie, '_mcp_call', live_group)
    user = {'id': user_id, 'city': 'Bengaluru', 'diet': 'veg', 'allergens': []}
    base = {'user': user, 'message': 'Close the group and place our order', 'token': 'owner-token'}
    try:
        waiting = asyncio.run(genie.run_genie({**base, 'conversation_id': approved_conversation}))
        assert waiting.get('__interrupt__')
        assert waiting['approval']['group_id'] == group_id
        assert waiting['approval']['status'] == 'WAITING_FOR_APPROVAL'
        assert placements == []
        approved = asyncio.run(genie.run_genie({
            **base, 'conversation_id': approved_conversation, 'message': 'Approve this group order',
        }, resume={
            'decision': 'approve', 'approval_id': waiting['approval']['approval_id'],
            'user_id': user_id, 'conversation_id': approved_conversation,
            'payment_method': 'COD', 'total': 282.0,
        }))
        assert approved['approval']['status'] == 'ORDER_CONFIRMED'
        assert placements == [(user_id, 'a' * 32)]

        rejected_waiting = asyncio.run(genie.run_genie({**base, 'conversation_id': rejected_conversation}))
        assert rejected_waiting.get('__interrupt__')
        rejected = asyncio.run(genie.run_genie({
            **base, 'conversation_id': rejected_conversation, 'message': 'Reject this group order',
        }, resume={
            'decision': 'reject', 'approval_id': rejected_waiting['approval']['approval_id'],
            'user_id': user_id, 'conversation_id': rejected_conversation,
            'payment_method': 'COD', 'total': 282.0,
        }))
        assert rejected['approval']['status'] == 'REJECTED'
        assert placements == [(user_id, 'a' * 32)]
    finally:
        with conn() as db:
            db.execute('DELETE FROM agent_messages WHERE conversation_id=?', (rejected_conversation,))
            db.execute('DELETE FROM agent_conversations WHERE id=?', (rejected_conversation,))
            db.execute('DELETE FROM agent_graph_checkpoints WHERE thread_id IN (?,?)', (
                f'{user_id}:{approved_conversation}', f'{user_id}:{rejected_conversation}',
            ))
        _cleanup(user_id, approved_conversation)


def test_graph_dispatches_multiple_cart_actions_and_order_followups(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'multi-' + uuid.uuid4().hex
    conversation_id = _conversation(user_id, user_id + '@example.test')
    plan_counts = {}
    calls = []
    dishes = [
        {'id': 'D1', 'name': 'Chicken Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'One Kitchen', 'city': 'Bengaluru', 'price': 220},
        {'id': 'D2', 'name': 'Mutton Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'One Kitchen', 'city': 'Bengaluru', 'price': 280},
    ]

    def fake_plan(state, config):
        message=state['message'];plan_counts[message]=plan_counts.get(message,0)+1
        if plan_counts[message]>1:return {'route':'done','response':'The backend request completed.'}
        if message.startswith('Add'):return {'route':'tools','pending_tool_calls':[
            {'name':'search_dishes','args':{'query':'biryani'}},
            {'name':'add_to_cart','args':{'dish_id':'D1','quantity':2}},
            {'name':'add_to_cart','args':{'dish_id':'D2','quantity':1}},
        ]}
        if message.startswith('Track'):return {'route':'tools','pending_tool_calls':[{'name':'track_order','args':{'order_id':'O-OLD'}}]}
        return {'route':'tools','pending_tool_calls':[{'name':'cancel_order','args':{'order_id':'O-OLD'}}]}

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        calls.append((name, dict(args)))
        if name == 'search_dishes': return dishes, None
        if name == 'add_to_cart': return {'items': [{'id': args['dish_id'], 'quantity': args['quantity']}], 'total': 500}, None
        if name == 'track_order': return {'order_id': 'O-OLD', 'status': 'OUT_FOR_DELIVERY'}, None
        if name == 'cancel_order': return {'order_id': 'O-OLD', 'status': 'CANCELLED'}, None
        raise AssertionError(name)

    monkeypatch.setattr(genie, '_plan_turn', fake_plan)
    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    try:
        state = {'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []}, 'conversation_id': conversation_id, 'message': 'Add two chicken biryanis and one mutton biryani.', 'token': 'multi-token'}
        result = asyncio.run(genie.run_genie(state))
        assert [call for call in calls if call[0] == 'add_to_cart'] == [
            ('add_to_cart', {'dish_id': 'D1', 'quantity': 2}), ('add_to_cart', {'dish_id': 'D2', 'quantity': 1}),
        ]
        assert result['tool_results'][1]['result']['items'][0]['quantity'] == 2
        for message, tool, actual_status in [('Track my order O-OLD', 'track_order', 'OUT_FOR_DELIVERY'), ('Cancel order O-OLD', 'cancel_order', 'CANCELLED')]:
            result = asyncio.run(genie.run_genie({**state, 'message': message}))
            assert result['tool_results'][-1]['tool'] == tool
            assert result['tool_results'][-1]['result']['status'] == actual_status
    finally:
        _cleanup(user_id, conversation_id)


def test_graph_handles_tool_and_llm_errors_without_losing_turn(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'errors-' + uuid.uuid4().hex
    conversation_id = _conversation(user_id, user_id + '@example.test')
    plans = iter([
        {'route': 'tools', 'pending_tool_calls': [{'name': 'search_dishes', 'args': {'query': 'chicken'}}]},
        {'route': 'done', 'response': 'The dish search failed. Please try another request.'},
    ])

    def fake_plan(state, config):
        return next(plans)

    async def failing_dispatch(*args, **kwargs):
        raise RuntimeError('catalogue unavailable')

    monkeypatch.setattr(genie, '_plan_turn', fake_plan)
    monkeypatch.setattr(genie, '_dispatch', failing_dispatch)
    try:
        result = asyncio.run(genie.run_genie({
            'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []},
            'conversation_id': conversation_id,
            'message': 'Show me chicken options.',
            'token': 'token-errors',
        }))
        assert result['response'] == 'The dish search failed. Please try another request.'
        assert result['tool_events'][-1]['status'] == 'failed'
        assert 'catalogue unavailable' in result['tool_results'][0]['error']
    finally:
        _cleanup(user_id, conversation_id)


def test_llm_failure_returns_safe_user_facing_reply(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'graph-test-key')
    user_id = 'llm-' + uuid.uuid4().hex
    conversation_id = _conversation(user_id, user_id + '@example.test')
    monkeypatch.setattr(genie, '_plan_turn', lambda state, config: {
        'route': 'done', 'response': 'I’m having trouble reaching the food service right now. Please try again in a moment.',
        'error': 'RuntimeError: provider unavailable',
    })
    try:
        result = asyncio.run(genie.run_genie({
            'user': {'id': user_id, 'city': 'Bengaluru', 'diet': 'veg', 'allergens': []},
            'conversation_id': conversation_id,
            'message': 'Find dinner.',
            'token': 'token-llm',
        }))
        reply = ''.join(asyncio.run(_collect(genie.stream_final_reply(result))))
        assert 'trouble reaching' in reply
        assert result['error'].startswith('RuntimeError')
    finally:
        _cleanup(user_id, conversation_id)


async def _collect(stream):
    return [chunk async for chunk in stream]


def test_add_action_asks_for_restaurant_when_matching_dish_is_ambiguous(monkeypatch):
    candidates = [
        {'id': 'D-M1', 'name': 'Mutton Biriyani', 'restaurant_id': 'R1', 'restaurant_name': 'Spice House', 'city': 'Bengaluru', 'price': 240},
        {'id': 'D-M2', 'name': 'Mutton Biriyani', 'restaurant_id': 'R2', 'restaurant_name': 'Biryani Corner', 'city': 'Bengaluru', 'price': 260},
    ]
    calls = []

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        calls.append((name, args))
        if name == 'search_dishes':
            return candidates, None
        raise AssertionError('ambiguous selection must not mutate the cart')

    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    state = {
        'user': {'id': 'u1', 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []},
        'message': 'Add two mutton biriyanis to my cart.',
        'constraints': {},
        'pending_tool_calls': [
            {'name': 'search_dishes', 'args': {'query': 'mutton biriyani'}},
            {'name': 'add_to_cart', 'args': {'dish_id': 'D-M1', 'quantity': 1}},
        ],
    }
    result = asyncio.run(genie._execute_tool_calls(state, {}))
    assert calls == [('search_dishes', {'query': 'mutton biriyani'})]
    assert 'Which restaurant' in result['response']
    assert result['pending_dish_quantity'] == 2
    assert {d['restaurant_name'] for d in result['pending_dish_choice']} == {'Spice House', 'Biryani Corner'}
    assert not any(event['status'] == 'complete' and event['tool'] == 'add_to_cart' for event in result['tool_events'])


def test_restaurant_followup_adds_exact_candidate_and_requested_quantity(monkeypatch):
    candidates = [
        {'id': 'D-M1', 'name': 'Mutton Biriyani', 'restaurant_id': 'R1', 'restaurant_name': 'Spice House', 'city': 'Bengaluru', 'price': 240},
        {'id': 'D-M2', 'name': 'Mutton Biriyani', 'restaurant_id': 'R2', 'restaurant_name': 'Biryani Corner', 'city': 'Bengaluru', 'price': 260},
    ]
    calls = []

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        calls.append((name, args))
        return {'items': [{'id': 'D-M1', 'name': 'Mutton Biriyani', 'restaurant_id': 'R1', 'quantity': args.get('quantity', 1), 'line_total': 480}], 'total': 534}, None

    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    result = asyncio.run(genie._execute_tool_calls({
        'user': {'id': 'u1', 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []},
        'message': 'Spice House, please.',
        'constraints': {},
        'pending_dish_choice': candidates,
        'pending_dish_quantity': 2,
        'pending_tool_calls': [{'name': 'add_to_cart', 'args': {'dish_id': 'D-M2', 'quantity': 1}}],
    }, {}))
    assert calls == [('add_to_cart', {'dish_id': 'D-M1', 'quantity': 2})]
    assert result['tool_events'][-1]['status'] == 'complete'
    assert result['tool_results'][0]['result']['items'][0]['quantity'] == 2
    assert result['pending_dish_choice'] == []


def test_cart_quantity_and_remove_one_are_backend_operations(monkeypatch):
    backend_calls = []

    async def fake_mcp(name, args, token):
        backend_calls.append((name, args))
        return {'items': [{'id': 'D1', 'quantity': 2}], 'total': 300}

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        backend_calls.append((name, args))
        return {'items': [{'id': 'D1', 'quantity': args.get('quantity', 0)}], 'total': 180}, None

    monkeypatch.setattr(genie, '_mcp_call', fake_mcp)
    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    user = {'id': 'u1', 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []}
    candidate = {'id': 'D1', 'name': 'Chicken Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'Spice House', 'city': 'Bengaluru'}

    update = asyncio.run(genie._execute_tool_calls({
        'user': user, 'message': 'Make it one.', 'constraints': {}, 'recommended_dish': candidate,
        'pending_tool_calls': [{'name': 'update_cart_quantity', 'args': {'dish_id': 'D1', 'quantity': 2}}],
    }, {}))
    assert ('update_cart_quantity', {'dish_id': 'D1', 'quantity': 1}) in backend_calls
    assert update['tool_results'][0]['result']['items'][0]['quantity'] == 1

    backend_calls.clear()
    remove = asyncio.run(genie._execute_tool_calls({
        'user': user, 'message': 'Remove one.', 'constraints': {}, 'recommended_dish': candidate,
        'pending_tool_calls': [{'name': 'remove_from_cart', 'args': {'dish_id': 'D1'}}],
    }, {}))
    assert ('view_cart', {}) in backend_calls
    assert ('update_cart_quantity', {'dish_id': 'D1', 'quantity': 1}) in backend_calls
    assert remove['tool_events'][-1]['tool'] == 'update_cart_quantity'
    assert remove['tool_events'][-1]['status'] == 'complete'


def test_cart_view_reports_real_backend_result_and_failed_add_is_not_success(monkeypatch):
    calls = []

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        calls.append(name)
        if name == 'view_cart':
            return {'items': [{'id': 'D1', 'name': 'Chicken Biryani', 'quantity': 2}], 'total': 360}, None
        raise RuntimeError('Restaurant is closed')

    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    user = {'id': 'u1', 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []}
    cart = asyncio.run(genie._execute_tool_calls({
        'user': user, 'message': 'Show my cart', 'constraints': {},
        'pending_tool_calls': [{'name': 'view_cart', 'args': {}}],
    }, {}))
    assert cart['tool_results'][0]['result']['items'][0]['quantity'] == 2
    assert cart['tool_results'][0]['result']['total'] == 360

    failed = asyncio.run(genie._execute_tool_calls({
        'user': user, 'message': 'Add chicken biryani', 'constraints': {},
        'recommended_dish': {'id': 'D1', 'name': 'Chicken Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'Spice House', 'city': 'Bengaluru'},
        'pending_tool_calls': [{'name': 'add_to_cart', 'args': {'dish_id': 'D1'}}],
    }, {}))
    assert failed['tool_events'][-1]['status'] == 'failed'
    assert 'Restaurant is closed' in failed['tool_results'][-1]['error']
    assert calls == ['view_cart', 'add_to_cart']


def test_repeated_llm_add_call_in_one_turn_is_deduplicated(monkeypatch):
    calls = []

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        calls.append((name, args))
        return {'items': [{'id': 'D1', 'quantity': args.get('quantity', 1)}], 'total': 200}, None

    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    result = asyncio.run(genie._execute_tool_calls({
        'user': {'id': 'u1', 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []},
        'message': 'Add chicken biryani.', 'constraints': {},
        'recommended_dish': {'id': 'D1', 'name': 'Chicken Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'Spice House', 'city': 'Bengaluru'},
        'pending_tool_calls': [
            {'name': 'add_to_cart', 'args': {'dish_id': 'D1', 'quantity': 1}},
            {'name': 'add_to_cart', 'args': {'dish_id': 'D1', 'quantity': 1}},
        ],
    }, {}))
    assert calls == [('add_to_cart', {'dish_id': 'D1', 'quantity': 1})]
    assert any(event['status'] == 'deduplicated' for event in result['tool_events'])


def test_cart_mutations_reject_foreign_city_and_items_not_in_cart(monkeypatch):
    dispatch_calls = []

    async def fake_mcp(name, args, token):
        return {'items': []}

    async def fake_dispatch(name, args, user, token, pending, explicit, constraints):
        dispatch_calls.append((name, args))
        return {'items': [], 'total': 0}, None

    monkeypatch.setattr(genie, '_mcp_call', fake_mcp)
    monkeypatch.setattr(genie, '_dispatch', fake_dispatch)
    user = {'id': 'u1', 'city': 'Bengaluru', 'diet': 'nonveg', 'allergens': []}
    foreign = asyncio.run(genie._execute_tool_calls({
        'user': user, 'message': 'Add chicken biryani', 'constraints': {},
        'recommended_dish': {'id': 'D1', 'name': 'Chicken Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'Delhi Kitchen', 'city': 'Delhi'},
        'pending_tool_calls': [{'name': 'add_to_cart', 'args': {'dish_id': 'D1'}}],
    }, {}))
    assert foreign['tool_events'][-1]['status'] == 'failed'
    assert 'not Bengaluru' in foreign['tool_results'][-1]['error']

    absent = asyncio.run(genie._execute_tool_calls({
        'user': user, 'message': 'Remove chicken biryani', 'constraints': {},
        'pending_tool_calls': [{'name': 'remove_from_cart', 'args': {'dish_id': 'D1'}}],
    }, {}))
    assert absent['tool_events'][-1]['status'] == 'failed'
    assert 'not in your cart' in absent['tool_results'][-1]['error']
    assert dispatch_calls == []


def test_search_filters_combined_budget_spice_diet_and_cuisine(monkeypatch):
    from app import main

    rows = [
        {'id': 'D1', 'name': 'Chicken Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'Biryani House', 'city': 'Chennai', 'price': 290, 'spice_level': 4, 'veg_type': 'nonveg', 'allergens': [], 'jain_friendly': False, 'prep_minutes': 20, 'rating': 4.4},
        {'id': 'D2', 'name': 'Chicken Biryani Mild', 'restaurant_id': 'R1', 'restaurant_name': 'Biryani House', 'city': 'Chennai', 'price': 250, 'spice_level': 1, 'veg_type': 'nonveg', 'allergens': [], 'jain_friendly': False, 'prep_minutes': 20, 'rating': 4.2},
        {'id': 'D3', 'name': 'Paneer Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'Biryani House', 'city': 'Chennai', 'price': 260, 'spice_level': 4, 'veg_type': 'veg', 'allergens': [], 'jain_friendly': False, 'prep_minutes': 20, 'rating': 4.1},
    ]
    calls = []

    async def fake_mcp(name, args, token):
        calls.append((name, args))
        return [row for row in rows if args.get('query','').casefold() in row['name'].casefold()]

    class FakeDb:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def execute(self, sql, args=()):
            if 'SELECT id,rating,price_band,lat,lng,is_open FROM restaurants' in sql:
                return type('Rows', (), {'fetchall': lambda self: [{'id': 'R1', 'rating': 4.6, 'price_band': 2, 'lat': 13.08, 'lng': 80.27, 'is_open': True}]})()
            return type('Rows', (), {'fetchall': lambda self: []})()

    monkeypatch.setattr(genie, '_mcp_call', fake_mcp)
    monkeypatch.setattr(main, 'conn', FakeDb)
    result, _ = asyncio.run(genie._dispatch(
        'search_dishes',
        {'city': 'Chennai', 'query': 'chicken', 'max_price': 300, 'category': 'South Indian'},
        {'id': 'search-user', 'city': 'Chennai', 'diet': 'nonveg', 'allergens': []},
        'token', None, False,
        {'city': 'Chennai', 'max_price': 300, 'spice_min': 3, 'diet': 'nonveg', 'category': 'South Indian'},
    ))
    assert calls == [('search_dishes', {'city': 'Chennai', 'query': 'chicken', 'max_price': 300, 'category': 'South Indian'})]
    assert [dish['id'] for dish in result] == ['D1']
    assert result[0]['price'] == 290


def test_search_returns_empty_without_fabricating_a_match(monkeypatch):
    async def fake_mcp(name, args, token): return []
    monkeypatch.setattr(genie, '_mcp_call', fake_mcp)
    result, _ = asyncio.run(genie._dispatch(
        'search_dishes', {'city': 'Pune', 'query': 'rare dish', 'max_price': 100, 'category': 'South Indian'},
        {'id': 'empty-user', 'city': 'Pune', 'diet': 'veg', 'allergens': []}, 'token', None, False,
        {'city': 'Pune', 'max_price': 100},
    ))
    assert result == []


def test_contextual_cheaper_and_lighter_followups_reuse_prior_preferences(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'recommend-test-key')
    seen = []

    def fake_plan(state, config):
        seen.append(dict(state['constraints']))
        return {'route': 'done', 'response': 'Here are matching options.'}

    monkeypatch.setattr(genie, '_plan_turn', fake_plan)
    user = {'id': 'recommend-user', 'city': 'Chennai', 'diet': 'nonveg', 'allergens': []}
    previous = {'id': 'D1', 'name': 'Chicken Biryani', 'restaurant_id': 'R1', 'restaurant_name': 'Biryani House', 'city': 'Chennai', 'price': 300}
    asyncio.run(genie._plan_node({
        'user': user, 'message': 'Show cheaper options.', 'constraints': {'category': 'South Indian', 'spice_min': 3}, 'recommended_dish': previous,
    }, {}))
    asyncio.run(genie._plan_node({
        'user': user, 'message': 'Anything lighter?', 'constraints': {'category': 'South Indian', 'spice_min': 3}, 'recommended_dish': previous,
    }, {}))
    assert seen[0] == {'category': 'South Indian', 'spice_min': 3, 'max_price': 299.99}
    assert seen[1] == {'category': 'Healthy', 'spice_min': 3}


def test_best_followup_chooses_highest_rated_real_candidate():
    candidates = [
        {'id': 'D1', 'name': 'Chicken Bowl', 'restaurant_id': 'R1', 'restaurant_name': 'Cafe One', 'city': 'Delhi', 'price': 220, 'rating': 4.2, 'restaurant_rating': 4.8},
        {'id': 'D2', 'name': 'Chicken Biryani', 'restaurant_id': 'R2', 'restaurant_name': 'Biryani House', 'city': 'Delhi', 'price': 280, 'rating': 4.7, 'restaurant_rating': 4.4},
    ]
    result = asyncio.run(genie._plan_node({
        'user': {'id': 'best-user', 'city': 'Delhi', 'diet': 'nonveg', 'allergens': []},
        'message': 'Which one is best?', 'dish_candidates': candidates, 'constraints': {},
    }, {}))
    assert result['recommended_dish']['id'] == 'D2'
    assert 'Biryani House' in result['response']
    assert result['tool_results'][0]['result'][0]['price'] == 280
