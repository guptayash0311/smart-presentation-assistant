import sys
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from shared.config import get_mongo

def test_get_mongo_fallback():
    db = get_mongo()
    assert db is not None
    res = db.test_collection.insert_one({"test": "data"})
    assert res.inserted_id is not None
    doc = db.test_collection.find_one({"test": "data"})
    assert doc["test"] == "data"
