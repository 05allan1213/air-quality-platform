from django.contrib.auth import get_user_model

from .normalization import Rejected


def require_operator(actor_id):
    user = get_user_model().objects.filter(pk=actor_id, is_active=True).first()
    if user is None or not user.has_perm("samples.run_fixture"):
        raise Rejected("permission_denied")
