from rest_framework import viewsets
from rest_framework.permissions import SAFE_METHODS


class ReadWriteSerializerMixin:
    """
    Lets a view use one serializer for reading (GET, HEAD, OPTIONS) and another for writing
    (POST, PUT, PATCH, DELETE). Set `read_serializer_class` and/or `write_serializer_class`;
    whichever is not set falls back to `serializer_class`.
    """

    read_serializer_class = None
    write_serializer_class = None

    def get_serializer_class(self):
        if self.request.method in SAFE_METHODS:
            serializer_class = self.read_serializer_class
        else:
            serializer_class = self.write_serializer_class
        return serializer_class or super().get_serializer_class()


class BaseViewSet(ReadWriteSerializerMixin, viewsets.GenericViewSet):
    """
    For a viewset that needs only some actions: add the mixins for those actions, e.g.
    `class MyViewSet(mixins.CreateModelMixin, BaseViewSet)`. It carries what every viewset shares,
    so nobody has to remember to add it by hand.
    """


class BaseModelViewSet(ReadWriteSerializerMixin, viewsets.ModelViewSet):
    """The base every full CRUD viewset builds on: list, retrieve, create, update and delete."""


class BaseReadOnlyModelViewSet(ReadWriteSerializerMixin, viewsets.ReadOnlyModelViewSet):
    """The base for viewsets that only list and retrieve."""
