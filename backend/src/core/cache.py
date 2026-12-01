from functools import lru_cache

# In-memory store to simulate a larger cache
# Structure: { query_string: { "answer": str, "source_documents": list } }
_manual_cache = {}

def get_cached_response(query: str, owner: str = ""):
    """Exact question for one user. A shared cache would return someone else's answer."""
    key = f"{owner}|{(query or '').strip().lower()}"
    if key in _manual_cache:
        print("--- Cache: HIT ---")
        return _manual_cache[key]
    print("--- Cache: MISS ---")
    return None


def cache_response(query: str, response: str, owner: str = ""):
    key = f"{owner}|{(query or '').strip().lower()}"
    _manual_cache[key] = response
    print("--- Cache: STORED ---")
