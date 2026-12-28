from django.db import connection
from django.http import JsonResponse


def health_check(request):
    """For load balancers and uptime checks: 200 if the app is up and the database answers, else 503."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
    except Exception:
        return JsonResponse({'status': 'unavailable'}, status=503)
    return JsonResponse({'status': 'ok'})
