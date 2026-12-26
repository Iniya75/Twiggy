import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Heart, LoaderCircle, Trash2 } from 'lucide-react';
import { api } from '../api';
import { getFoodImage } from '../data/foodImageMap';

type WishlistDish = {
  id: string;
  name: string;
  restaurant_name: string;
  city: string;
  image_path?: string | null;
  price: number;
  veg_type: string;
};

export function WishlistSync({ userId, favouriteIds, onLoad, onError }: {
  userId?: string;
  favouriteIds: string[];
  onLoad: (dishIds: string[]) => void;
  onError: (message: string) => void;
}) {
  const readyUser = useRef('');
  const savedIds = useRef<string[]>([]);
  const desiredIds = useRef(favouriteIds);
  const mutationQueue = useRef<Promise<void>>(Promise.resolve());
  desiredIds.current = favouriteIds;

  useEffect(() => {
    let active = true;
    if (!userId) {
      readyUser.current = '';
      savedIds.current = [];
      localStorage.removeItem('tg_favourites');
      onLoad([]);
      return () => { active = false; };
    }
    api.get('/api/wishlist')
      .then(response => {
        if (active) {
          const ids = response.data.dishes.map((dish: WishlistDish) => dish.id);
          readyUser.current = userId;
          savedIds.current = ids;
          localStorage.setItem('tg_favourites', JSON.stringify(ids));
          onLoad(ids);
        }
      })
      .catch(() => {
        if (active) onError('Your wishlist could not be loaded. Please try again.');
      });
    return () => { active = false; };
  }, [userId, onLoad, onError]);

  useEffect(() => {
    if (!userId || readyUser.current !== userId) return;
    mutationQueue.current = mutationQueue.current.then(async () => {
      if (readyUser.current !== userId) return;
      const desired = [...desiredIds.current];
      const saved = [...savedIds.current];
      const added = desired.filter(id => !saved.includes(id));
      const removed = saved.filter(id => !desired.includes(id));
      if (!added.length && !removed.length) return;
      try {
        await Promise.all([
          ...added.map(id => api.put(`/api/wishlist/dishes/${id}`)),
          ...removed.map(id => api.delete(`/api/wishlist/dishes/${id}`)),
        ]);
        savedIds.current = desired;
      } catch {
        onError('Your wishlist change could not be saved. Please try again.');
        onLoad(saved);
      }
    }).catch(() => {
      onError('Your wishlist could not be updated. Please try again.');
    });
  }, [userId, favouriteIds, onLoad, onError]);

  return null;
}

export function Wishlist({ open, userId, onClose, onRemoved }: {
  open: boolean;
  userId?: string;
  onClose: () => void;
  onRemoved: (dishId: string) => void;
}) {
  const [dishes, setDishes] = useState<WishlistDish[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [removingId, setRemovingId] = useState('');

  useEffect(() => {
    if (!open || !userId) return;
    let active = true;
    setLoading(true);
    setError('');
    api.get('/api/wishlist')
      .then(response => {
        if (active) setDishes(response.data.dishes);
      })
      .catch(() => {
        if (active) setError('Your wishlist could not be loaded. Please try again.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [open, userId]);

  const remove = async (dishId: string) => {
    if (removingId) return;
    setRemovingId(dishId);
    setError('');
    try {
      await api.delete(`/api/wishlist/dishes/${dishId}`);
      setDishes(items => items.filter(item => item.id !== dishId));
      onRemoved(dishId);
    } catch {
      setError('That dish could not be removed from your wishlist.');
    } finally {
      setRemovingId('');
    }
  };

  if (!open) return null;
  return <div className="wishlist-overlay" role="dialog" aria-modal="true" aria-labelledby="wishlist-title">
    <section className="wishlist-page">
      <header className="wishlist-header">
        <div><div className="eyebrow">YOUR SAVED MENU</div><h2 id="wishlist-title">Likes &amp; Wishlist <Heart size={20}/></h2></div>
        <button className="secondary wishlist-back" onClick={onClose}><ArrowLeft size={15}/> Back to browsing</button>
      </header>
      {!userId
        ? <p className="empty panel">Sign in to save and revisit your liked dishes.</p>
        : loading
          ? <div className="loading-restaurants" role="status"><LoaderCircle className="spin" size={17}/> Loading your wishlist…</div>
          : error
            ? <div className="empty" role="alert">{error}</div>
            : dishes.length
              ? <div className="wishlist-grid">{dishes.map(dish => <article className="wishlist-card" key={dish.id}>
                <img src={getFoodImage(dish) || undefined} alt={dish.name} loading="lazy" onError={event => { event.currentTarget.style.visibility = 'hidden'; }}/>
                <div><b>{dish.name}</b><span>{dish.restaurant_name} · {dish.city}</span><small>{dish.veg_type}</small></div>
                <strong>₹{dish.price}</strong>
                <button aria-label={`Remove ${dish.name} from wishlist`} disabled={removingId === dish.id} onClick={() => remove(dish.id)}>{removingId === dish.id ? <LoaderCircle className="spin" size={15}/> : <Trash2 size={15}/>}</button>
              </article>)}</div>
              : <div className="empty panel"><Heart size={24}/><b>Your wishlist is empty.</b><span>Tap a dish’s heart to save it here.</span></div>}
    </section>
  </div>;
}
