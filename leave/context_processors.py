def nav(request):
    """Badge counts for the navigation bar."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    from leave.selectors import APPROVER_ROLES, pending_approvals

    count = pending_approvals(user).count() if user.role in APPROVER_ROLES else 0
    return {"nav_pending_approvals": count}
