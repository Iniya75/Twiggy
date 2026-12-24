from app.main import init_db
import json
summary=init_db()
print(json.dumps(summary,indent=2))
