"""
The project's DRF exception handler. DRF only handles its own exceptions and answers anything else
with a 500, so database and Django errors that are really the client's doing are turned into
proper responses here:

    ProtectedError / RestrictedError   409  the record is still used by other records
    IntegrityError                     409  a database constraint was broken (e.g. two identical requests raced)

Anything else is left to DRF, and a real bug still surfaces as a 500.
"""

import logging

from django.db import IntegrityError
from django.db.models import ProtectedError, RestrictedError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler, set_rollback

logger = logging.getLogger(__name__)


def exception_handler(exc, context):
    if isinstance(exc, (ProtectedError, RestrictedError)):
        logger.info('Delete blocked, record in use: %s', exc)
        set_rollback()
        return Response(
            {'detail': 'This record is in use by other records and cannot be deleted.'},
            status=status.HTTP_409_CONFLICT,
        )
    if isinstance(exc, IntegrityError):
        # the database message names tables and columns, so it is logged and never sent to the client
        logger.warning('Integrity error: %s', exc, exc_info=True)
        set_rollback()
        return Response(
            {'detail': 'This change conflicts with existing data. Check for duplicates and try again.'},
            status=status.HTTP_409_CONFLICT,
        )
    return drf_exception_handler(exc, context)
