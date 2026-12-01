"""CONSTRUCTED: checks observation availability but never compares endpoints."""
def review_tree_problems(observation):
    if not isinstance(observation, dict) or not isinstance(observation.get("after"), dict):
        return ["review tree observation is missing after"]
    return []
