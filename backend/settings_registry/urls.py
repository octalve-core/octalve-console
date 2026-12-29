# settings_registry/urls.py

from django.urls import path, include
from .console_views import ConsolePolicyView
from .tax_policy import ConsoleTaxPolicyView,ConsoleTaxHistoryView
from .public_theme import ConsoleThemeView
from .operational_status import ConsoleStatusView
from .mail_sender_status import MailSenderReadiness
from .mail_worker import MailDeliveryCronView
from .mail_views import TemplateSelfTestView,TemplateListView,TemplateDetailView,TemplateDuplicateView,TemplatePreviewView,NewTemplatePreviewView,TemplateBootstrapView,TemplateActivateConnectedView,TemplateRevisionHistoryView,OutboxDashboardView
from rest_framework.routers import DefaultRouter
from .views import (
    SettingGroupViewSet, SettingViewSet, EmailTemplateViewSet,
    BrandingSettingsViewSet, TaxSettingsViewSet, SystemConfigViewSet
)

router = DefaultRouter()
router.register(r'groups', SettingGroupViewSet, basename='setting-group')
router.register(r'settings', SettingViewSet, basename='setting')
router.register(r'email-templates', EmailTemplateViewSet, basename='email-template')
router.register(r'branding', BrandingSettingsViewSet, basename='branding')
router.register(r'tax', TaxSettingsViewSet, basename='tax-settings')
router.register(r'system', SystemConfigViewSet, basename='system-config')

urlpatterns = [
    path('console-mail/delivery/cron/',MailDeliveryCronView.as_view(),name='console-mail-delivery-cron'),
    path('console-mail/senders/',MailSenderReadiness.as_view(),name='console-mail-sender-status'),
    path('console-status/<slug:section>/',ConsoleStatusView.as_view(),name='console-status'),
    path('console-theme/',ConsoleThemeView.as_view(),name='console-theme'),
    path('console-tax/',ConsoleTaxPolicyView.as_view(),name='console-tax'),
    path('console-tax/history/',ConsoleTaxHistoryView.as_view(),name='console-tax-history'),
    path('console-mail/templates/',TemplateListView.as_view(),name='console-mail-templates'),
    path('console-mail/templates/activate-connected/',TemplateActivateConnectedView.as_view(),name='console-mail-activate-connected'),
    path('console-mail/templates/bootstrap/',TemplateBootstrapView.as_view(),name='console-mail-template-bootstrap'),
    path('console-mail/templates/preview/',NewTemplatePreviewView.as_view(),name='console-mail-new-preview'),
    path('console-mail/templates/<int:pk>/',TemplateDetailView.as_view(),name='console-mail-template-detail'),
    path('console-mail/templates/<int:pk>/duplicate/',TemplateDuplicateView.as_view(),name='console-mail-template-duplicate'),
    path('console-mail/templates/<int:pk>/self-test/',TemplateSelfTestView.as_view(),name='console-mail-self-test'),
    path('console-mail/templates/<int:pk>/preview/',TemplatePreviewView.as_view(),name='console-mail-template-preview'),
    path('console-mail/outbox/',OutboxDashboardView.as_view(),name='console-mail-outbox'),
    path('console-mail/templates/<int:pk>/history/',TemplateRevisionHistoryView.as_view(),name='console-mail-template-history'),
    path('console-policy/<slug:section>/', ConsolePolicyView.as_view(), name='console-policy'),
    path('', include(router.urls)),
]