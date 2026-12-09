"""
Views for the reports app.

This module provides a viewset for generating and retrieving reports.
The viewset is read-only for existing reports but allows for the creation
of new report generation tasks. It includes filtering and a custom action
for downloading report files.
"""
from django.http import FileResponse
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema_view
from rest_framework import filters, mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from utils.schema import REPORT_SCHEMA

from .models import Report
from .serializers import ReportSerializer
from .services import generate_report


@extend_schema_view(**REPORT_SCHEMA)
class ReportViewSet(mixins.CreateModelMixin,
                    mixins.RetrieveModelMixin,
                    mixins.ListModelMixin,
                    viewsets.GenericViewSet):
    queryset = Report.objects.all().select_related('generated_by')
    serializer_class = ReportSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        """ADMIN and MANAGER see all reports; PHARMACIST and STAFF see only their own."""
        if getattr(self, 'swagger_fake_view', False):
            return Report.objects.none()
        qs = super().get_queryset()
        if getattr(self.request.user, 'role', None) in ('ADMIN', 'MANAGER'):
            return qs
        return qs.filter(generated_by=self.request.user)
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = {
        'report_type': ['exact'],
        'status': ['exact'],
        'generated_at': ['gte', 'lte', 'exact'],
    }
    ordering_fields = ['generated_at', 'report_type', 'status']
    ordering = ['-generated_at']

    def perform_create(self, serializer):
        """Create the Report and generate its output synchronously."""
        report = serializer.save(generated_by=self.request.user)
        serializer.instance = generate_report(report)

    @action(detail=True, methods=['get'], url_path='download')
    def download(self, request, pk=None):
        report = self.get_object()
        if report.is_available and report.report_file:
            try:
                # This provides a streaming response, efficient for large files
                return FileResponse(report.report_file.open('rb'), as_attachment=True)
            except FileNotFoundError:
                return Response(
                    {'error': 'Report file not found on storage.'},
                    status=status.HTTP_404_NOT_FOUND
                )
        return Response(
            {'error': 'Report is not available for download.'},
            status=status.HTTP_404_NOT_FOUND
        )
