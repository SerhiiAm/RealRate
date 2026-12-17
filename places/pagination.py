from rest_framework.pagination import PageNumberPagination


class EstablishmentPagination(PageNumberPagination):
    page_size = 20
