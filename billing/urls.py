from django.urls import path
from django.views.generic import RedirectView
from . import views, views_batches

app_name = 'billing'

urlpatterns = [
    # Customer dashboard
    path('customer/dashboard/', views.customer_dashboard, name='customer_dashboard'),
    path('customer/bills/', views.customer_bills, name='customer_bills'),
    path('customer/bill/<int:bill_id>/', views.bill_detail, name='bill_detail'),
    
    
    # Staff dashboard
    path('staff/dashboard/', views.staff_dashboard, name='staff_dashboard'),
    path('staff/activities/', views.staff_activities, name='staff_activities'),
    path('staff/bills/create/', views.create_bill, name='create_bill'),
    # Monthly billing from a spreadsheet
    path('staff/monthly-billing/', views_batches.monthly_billing, name='monthly_billing'),
    path('staff/monthly-billing/sheet/', views_batches.download_reading_sheet, name='download_reading_sheet'),
    path('staff/monthly-billing/<int:batch_id>/', views_batches.billing_batch, name='billing_batch'),
    path('staff/monthly-billing/<int:batch_id>/create-bills/', views_batches.submit_billing_batch, name='submit_billing_batch'),
    path('staff/monthly-billing/<int:batch_id>/discard/', views_batches.discard_billing_batch, name='discard_billing_batch'),
    path('staff/monthly-billing/<int:batch_id>/undo/', views_batches.undo_billing_batch, name='undo_billing_batch'),
    path('staff/guide/', views.staff_guide, name='staff_guide'),
    path('staff/bills/<int:bill_id>/edit/', views.edit_bill, name='edit_bill'),
    path('staff/customers/', views.customer_list, name='customer_list'),
    path('staff/customers/<int:customer_id>/', views.customer_detail, name='customer_detail'),
    path('staff/customers/<int:customer_id>/suspend/', views.suspend_customer, name='suspend_customer'),
    path('staff/customers/<int:customer_id>/reinstate/', views.reinstate_customer, name='reinstate_customer'),
    path('staff/membership-requests/', views.membership_requests, name='membership_requests'),
    path('staff/membership-requests/<int:request_id>/approve/', views.approve_membership, name='approve_membership'),
    path('staff/membership-requests/<int:request_id>/reject/', views.reject_membership, name='reject_membership'),
    
    # Staff extras
    path('staff/complaints/', views.staff_complaints, name='staff_complaints'),
    path('staff/reports/', views.staff_reports, name='staff_reports'),
    # Backward-compatible redirect: staff payments under billing -> payments app
    path('staff/payments/', RedirectView.as_view(url='/payments/staff/payments/', permanent=False)),
    
    # Water updates
    path('staff/water-updates/', views.water_updates_list, name='water_updates_list'),
    path('staff/water-updates/create/', views.create_water_update, name='create_water_update'),
    path('staff/water-updates/<int:update_id>/edit/', views.edit_water_update, name='edit_water_update'),
    path('staff/water-updates/<int:update_id>/delete/', views.delete_water_update, name='delete_water_update'),
    
    # Public water updates
    path('water-updates/', views.public_water_updates, name='public_water_updates'),
]
