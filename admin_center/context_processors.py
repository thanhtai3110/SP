from django.conf import settings


def parkly_globals(request):
    return {
        'GOOGLE_MAPS_API_KEY': getattr(settings, 'GOOGLE_MAPS_API_KEY', ''),
        'PARKLY_BRAND': 'Smart Parking',
        'CURRENT_USER_ROLE': request.user.role if request.user.is_authenticated else 'GUEST',
    }
