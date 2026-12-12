from .models import Campaign
from .phones import local_format


def campaign(request):
    user = getattr(request, 'user', None)
    return {
        'campaign': Campaign.current(),
        'display_name': (local_format(user.phone_number) or user.username) if user and user.is_authenticated else '',
    }
