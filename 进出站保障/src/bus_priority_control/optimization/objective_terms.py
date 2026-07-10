from __future__ import annotations

import json


def terms_to_json(terms: dict) -> str:
    return json.dumps(terms, ensure_ascii=False, sort_keys=True)

