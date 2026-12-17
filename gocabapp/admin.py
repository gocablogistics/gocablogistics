import logging

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.helpers import ActionForm
from django.contrib.auth.models import User
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from .models import *
from .services.cash_debt_service import charge_cash_commission, settle_cash_debt
from .services.payment_service import refund_ride_payment
from .services.payout_service import (
    create_payout_for_ride,
    initiate_transfer_for_batch,
    initiate_transfer_for_payout,
    run_weekly_payouts,
)
from .services.push_service import send_push_to_user
from .services.ride_events import notify_driver_pool, notify_notification_count, notify_rider
from .utils.branded_mail import send_branded_email

logger = logging.getLogger(__name__)


class DriverReviewActionForm(ActionForm):
    reason = forms.CharField(
        required=False,
        label="Reason (used by 'Mark as not verified')",
        widget=forms.TextInput(attrs={"style": "width: 320px"}),
    )


admin.site.register(Rider)
admin.site.register(Notification)


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    list_display = [
        "user", "is_busy", "current_ride", "verification_status",
        "vehicle_model", "cash_debt_display", "documents_links",
    ]
    list_filter = ["is_busy", "is_approved", "needs_reverification", "vehicle_type"]
    readonly_fields = ["is_busy", "current_ride"]
    action_form = DriverReviewActionForm
    actions = ["make_available", "approve_drivers", "mark_not_verified", "settle_cash_debt"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("user", "current_ride")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "current_ride":
            kwargs["queryset"] = RideRequest.objects.filter(status__in=["accepted", "started"])
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    @admin.display(description="Status")
    def verification_status(self, obj):
        if obj.is_approved:
            color, label = "#2a2", "Approved"
        elif obj.needs_reverification:
            color, label = "crimson", "Needs re-check"
        else:
            color, label = "#cc8400", "Pending review"
        return format_html('<span style="color: {}; font-weight: bold;">{}</span>', color, label)

    @admin.display(description="Cash debt")
    def cash_debt_display(self, obj):
        if obj.cash_debt <= 0:
            return "N/A"
        color = "crimson" if obj.cash_debt >= settings.CASH_DEBT_BLOCK_THRESHOLD else "#cc8400"
        return format_html('<span style="color: {}; font-weight: bold;">₦{}</span>', color, obj.cash_debt)

    @admin.display(description="Documents")
    def documents_links(self, obj):
        fields = [
            ("License", obj.drivers_license),
            ("Selfie", obj.passport_photo),
            ("NIN slip", obj.nin_slip_photo),
            ("Vehicle photo", obj.vehicle_picture),
        ]
        return format_html_join(
            " | ",
            "{}",
            (
                (
                    format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', f.url, label)
                    if f else format_html('<span style="color:#999">{}</span>', label),
                )
                for label, f in fields
            ),
        )

    @admin.action(description="Settle cash debt (clears balance, unblocks driver)")
    def settle_cash_debt(self, request, queryset):
        settled = 0
        for driver in queryset:
            entry = settle_cash_debt(driver)
            if entry:
                settled += 1
                message = (f"Your cash-ride commission balance (₦{entry.amount:,.2f}) has been settled. "
                           "You can go online again.")
                Notification.objects.create(user=driver.user, message=message, is_active=True)
                count = Notification.objects.filter(user=driver.user, is_active=True).count()
                notify_notification_count(driver.user_id, count)
                send_push_to_user(driver.user_id, "Cash debt settled", message)
        self.message_user(request, f"Settled cash debt for {settled} driver(s) with an outstanding balance.")

    @admin.action(description="Mark selected drivers as available")
    def make_available(self, request, queryset):
        updated = 0
        for driver in queryset:
            try:
                driver.is_busy = False
                driver.current_ride = None
                driver.save()
                updated += 1
            except Exception as e:
                self.message_user(request, f"Error updating driver {driver}: {e}", level=messages.ERROR)
        self.message_user(request, f"Successfully made {updated} drivers available.")

    @admin.action(description="Approve selected drivers")
    def approve_drivers(self, request, queryset):
        # save() one by one so the post_save signal notifies each driver.
        updated = 0
        for driver in queryset:
            driver.is_approved = True
            driver.needs_reverification = False
            driver.rejection_reason = ""
            driver.save(update_fields=["is_approved", "needs_reverification", "rejection_reason"])
            updated += 1
        self.message_user(request, f"Approved {updated} driver(s).")

    @admin.action(description="Mark as not verified (uses the Reason box above)")
    def mark_not_verified(self, request, queryset):
        reason = (request.POST.get("reason") or "").strip()
        updated = 0
        for driver in queryset:
            driver.is_approved = False
            driver.needs_reverification = True
            driver.rejection_reason = reason
            driver.save(update_fields=["is_approved", "needs_reverification", "rejection_reason"])
            updated += 1
            if driver.user.email:
                try:
                    send_branded_email(
                        subject="GoCab: your driver documents need another look",
                        to=[driver.user.email],
                        template_name="email/driver_notice.html",
                        context={"name": driver.full_name, "reason": reason},
                    )
                except Exception:
                    logger.exception("Failed to email driver id=%s about rejection", driver.id)
        self.message_user(request, f"Marked {updated} driver(s) as needing re-verification.")


@admin.register(RideRequest)
class RideRequestAdmin(admin.ModelAdmin):
    list_display = [
        "id", "passenger_info", "driver_info", "current_location_short", "destination_short",
        "status_badge", "payment_status_badge", "total_fare", "requested_at_short", "ride_duration",
    ]
    list_filter = ["status", "payment_status", "requested_at", "driver"]
    search_fields = [
        "passenger__username", "passenger__email", "driver__username",
        "current_location", "destination", "payment_reference",
    ]
    readonly_fields = [
        "requested_at", "accepted_at", "started_at", "completed_at",
        "cancelled_at", "paid_at", "driver_earnings_display",
    ]
    fieldsets = (
        ("Ride Information", {"fields": (
            "passenger", "driver", "status",
            ("requested_at", "accepted_at"), ("started_at", "completed_at"), "cancelled_at",
        )}),
        ("Location Details", {"fields": (
            "current_location", ("pickup_latitude", "pickup_longitude"),
            "destination", ("destination_latitude", "destination_longitude"),
        )}),
        ("Payment Information", {"fields": (
            "payment_status", "payment_reference", "paid_at", ("base_fare", "surge_multiplier"),
            ("distance_fare", "time_fare"), "total_fare", "driver_earnings_display",
        )}),
        ("Ride Metrics", {"fields": (("distance_km", "duration_min"),), "classes": ("collapse",)}),
    )
    actions = ["mark_as_completed", "mark_as_cancelled", "cleanup_old_rides"]
    list_per_page = 25
    date_hierarchy = "requested_at"
    ordering = ["-requested_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("passenger", "driver")

    @admin.display(description="Passenger")
    def passenger_info(self, obj):
        return f"{obj.passenger.username} ({obj.passenger.email})"

    @admin.display(description="Driver")
    def driver_info(self, obj):
        if obj.driver:
            return f"{obj.driver.username} ({obj.driver.email})"
        return "No driver assigned"

    @admin.display(description="Pickup")
    def current_location_short(self, obj):
        text = obj.current_location
        return text[:30] + "..." if len(text) > 30 else text

    @admin.display(description="Destination")
    def destination_short(self, obj):
        text = obj.destination
        return text[:30] + "..." if len(text) > 30 else text

    def _badge(self, color, label):
        return format_html(
            '<span style="background: {}; color: white; padding: 3px 8px; '
            'border-radius: 10px; font-size: 12px;">{}</span>', color, label.upper())

    @admin.display(description="Status")
    def status_badge(self, obj):
        colors = {"pending": "orange", "accepted": "blue", "started": "green",
                  "completed": "gray", "cancelled": "red"}
        return self._badge(colors.get(obj.status, "gray"), obj.get_status_display())

    @admin.display(description="Payment")
    def payment_status_badge(self, obj):
        colors = {"pending": "orange", "paid": "green", "failed": "red", "refunded": "blue",
                  "reported": "#cc8400", "disputed": "crimson"}
        return self._badge(colors.get(obj.payment_status, "gray"), obj.get_payment_status_display())

    @admin.display(description="Requested")
    def requested_at_short(self, obj):
        return timezone.localtime(obj.requested_at).strftime("%b %d, %H:%M")

    @admin.display(description="Duration")
    def ride_duration(self, obj):
        if obj.started_at and obj.completed_at:
            return f"{int((obj.completed_at - obj.started_at).total_seconds() / 60)} min"
        return "-"

    @admin.display(description="Driver Earnings")
    def driver_earnings_display(self, obj):
        return f"₦{obj.driver_earnings:,.2f}"

    def _close_rides(self, queryset, status, time_field):
        """Only closes rides still in progress, saves each one so signals run,
        and frees the driver who was on it."""
        closed = 0
        for ride in queryset.filter(status__in=["pending", "accepted", "started"]):
            ride.status = status
            setattr(ride, time_field, timezone.now())
            ride.save(update_fields=["status", time_field])
            profile = getattr(ride.driver, "driver", None) if ride.driver else None
            if profile and profile.current_ride_id == ride.id:
                profile.set_available()
            closed += 1
        return closed

    @admin.action(description="Mark selected rides as completed")
    def mark_as_completed(self, request, queryset):
        closed = self._close_rides(queryset, "completed", "completed_at")
        self.message_user(request, f"{closed} rides marked as completed.")

    @admin.action(description="Mark selected rides as cancelled")
    def mark_as_cancelled(self, request, queryset):
        closed = self._close_rides(queryset, "cancelled", "cancelled_at")
        self.message_user(request, f"{closed} rides marked as cancelled.")

    @admin.action(description="Clean up old cancelled rides (7+ days)")
    def cleanup_old_rides(self, request, queryset):
        deleted = RideRequest.cleanup_canceled_rides(days_old=7)
        self.message_user(request, f"Cleaned up {deleted} old cancelled rides.")


@admin.register(PaymentDispute)
class PaymentDisputeAdmin(admin.ModelAdmin):
    """A fresh report restricts nobody. A human reads both statements, follows
    up by phone/WhatsApp, then picks an action. Nothing auto-decides."""

    list_display = [
        "id", "ride", "rider_name", "driver_name", "status", "rider_account_status",
        "driver_account_status", "created_at", "rider_responded_at",
    ]
    list_filter = ["status"]
    readonly_fields = ["ride", "created_at", "rider_responded_at", "resolved_at"]
    actions = ["flag_rider", "flag_driver", "resolve_rider_paid", "refund_rider",
               "dismiss_dispute", "ban_rider", "ban_driver"]

    def rider_name(self, obj):
        user = obj.ride.passenger
        return getattr(getattr(user, "rider", None), "full_name", None) or user.username

    def driver_name(self, obj):
        user = obj.ride.driver
        if not user:
            return "N/A"
        return getattr(getattr(user, "driver", None), "full_name", None) or user.username

    @admin.display(description="Rider account")
    def rider_account_status(self, obj):
        if obj.ride.payment_status == "disputed":
            return mark_safe('<span style="color: crimson; font-weight: bold;">Flagged, blocked</span>')
        if obj.ride.payment_status == "reported":
            return mark_safe('<span style="color: #cc8400;">Awaiting review</span>')
        return "N/A"

    @admin.display(description="Driver account")
    def driver_account_status(self, obj):
        profile = getattr(obj.ride.driver, "driver", None) if obj.ride.driver else None
        if profile and profile.is_flagged:
            return mark_safe('<span style="color: crimson; font-weight: bold;">Flagged, blocked</span>')
        if obj.rider_statement and obj.status == "open":
            return mark_safe('<span style="color: #cc8400;">Awaiting review</span>')
        return "N/A"

    def _close(self, dispute, status, note):
        dispute.status = status
        dispute.resolved_at = timezone.now()
        dispute.resolution_note = dispute.resolution_note or note
        dispute.save(update_fields=["status", "resolved_at", "resolution_note"])

    @admin.action(description="Flag rider (block from booking pending resolution)")
    def flag_rider(self, request, queryset):
        flagged = 0
        for dispute in queryset.filter(status="open"):
            ride = dispute.ride
            if ride.payment_status != "disputed":
                ride.payment_status = "disputed"
                ride.save(update_fields=["payment_status"])
            # Flags the account itself, so it doesn't clear when this ride is paid.
            profile = getattr(ride.passenger, "rider", None)
            if profile and not profile.is_flagged:
                profile.is_flagged = True
                profile.flagged_reason = dispute.driver_statement or "Flagged by admin"
                profile.save(update_fields=["is_flagged", "flagged_reason"])
            notify_rider(ride.id, {
                "type": "ride_update", "event": "payment_disputed", "ride_id": ride.id,
                "message": "An admin reviewed your driver's report and flagged your account. "
                           "Pay or respond to the dispute to continue booking rides.",
            })
            flagged += 1
        self.message_user(request, f"Flagged {flagged} rider account(s), blocked from booking until resolved.")

    @admin.action(description="Flag driver (block from going online pending resolution)")
    def flag_driver(self, request, queryset):
        flagged = 0
        for dispute in queryset.filter(status="open"):
            user = dispute.ride.driver
            if not user or not hasattr(user, "driver"):
                continue
            profile = user.driver
            if profile.is_flagged:
                continue
            profile.is_flagged = True
            profile.flagged_reason = dispute.rider_statement or "Flagged by admin"
            profile.save(update_fields=["is_flagged", "flagged_reason"])
            message = ("An admin reviewed a rider's report and flagged your account. "
                       "Contact support before going online again.")
            Notification.objects.filter(user=user, is_active=True).delete()
            Notification.objects.create(user=user, message=message, is_active=True)
            notify_notification_count(user.id, 1)
            send_push_to_user(user.id, "Account flagged", message)
            flagged += 1
        self.message_user(request, f"Flagged {flagged} driver account(s), blocked from going online until resolved.")

    @admin.action(description="Resolve: mark ride paid (unblocks rider)")
    def resolve_rider_paid(self, request, queryset):
        updated = 0
        for dispute in queryset.filter(status="open"):
            ride = dispute.ride
            ride.payment_status = "paid"
            ride.paid_at = ride.paid_at or timezone.now()
            ride.save(update_fields=["payment_status", "paid_at"])
            self._close(dispute, "resolved", "Resolved by admin, marked paid.")
            notify_rider(ride.id, {
                "type": "ride_update", "event": "payment_completed", "ride_id": ride.id,
                "message": "Your payment dispute was resolved. Thank you.",
            })
            # Disputes can be on cash or online rides; route the money accordingly.
            if ride.payment_method == "cash":
                charge_cash_commission(ride)
            else:
                create_payout_for_ride(ride)
            updated += 1
        self.message_user(request, f"Resolved {updated} dispute(s), ride(s) marked paid, rider(s) unblocked.")

    @admin.action(description="Refund rider's payment via Paystack")
    def refund_rider(self, request, queryset):
        refunded = failed = 0
        for dispute in queryset.filter(status="open"):
            ride = dispute.ride
            body, status_code = refund_ride_payment(
                ride, reason=dispute.rider_statement or "Dispute resolved in rider's favor")
            if status_code != 200:
                failed += 1
                self.message_user(request, f"Dispute #{dispute.id}: refund failed. {body.get('error')}",
                                  level=messages.ERROR)
                continue
            self._close(dispute, "resolved", "Resolved by admin, rider refunded.")
            notify_rider(ride.id, {
                "type": "ride_update", "event": "payment_refunded", "ride_id": ride.id,
                "message": "Your payment was refunded.",
            })
            refunded += 1
        suffix = f" {failed} failed, see above." if failed else ""
        self.message_user(request, f"Refunded {refunded} ride(s).{suffix}")

    @admin.action(description="Dismiss: clear any block/flag without changing payment")
    def dismiss_dispute(self, request, queryset):
        updated = 0
        for dispute in queryset.filter(status="open"):
            ride = dispute.ride
            # A conduct report never touches payment, so a paid ride stays paid.
            if ride.payment_status in ("reported", "disputed"):
                ride.payment_status = "pending"
                ride.save(update_fields=["payment_status"])

            driver_profile = getattr(ride.driver, "driver", None) if ride.driver else None
            if driver_profile and driver_profile.is_flagged:
                driver_profile.is_flagged = False
                driver_profile.flagged_reason = ""
                driver_profile.save(update_fields=["is_flagged", "flagged_reason"])
                count = Notification.objects.filter(user=ride.driver, is_active=True).count()
                notify_notification_count(ride.driver.id, count)

            rider_profile = getattr(ride.passenger, "rider", None)
            if rider_profile and rider_profile.is_flagged:
                rider_profile.is_flagged = False
                rider_profile.flagged_reason = ""
                rider_profile.save(update_fields=["is_flagged", "flagged_reason"])

            self._close(dispute, "dismissed", "Dismissed by admin, report did not hold up.")
            count = Notification.objects.filter(user=ride.passenger, is_active=True).count()
            notify_notification_count(ride.passenger.id, count)
            updated += 1
        self.message_user(request, f"Dismissed {updated} dispute(s). Any block/flag cleared, ride(s) left as-is.")

    def _cancel_other_active_rides(self, user, exclude_ride_id):
        others = RideRequest.objects.filter(
            passenger=user, status__in=["pending", "accepted", "started"]
        ).exclude(id=exclude_ride_id)
        for ride in others:
            had_driver = ride.driver_id is not None
            ride.status = "cancelled"
            ride.cancelled_at = timezone.now()
            ride.save(update_fields=["status", "cancelled_at"])
            if had_driver and hasattr(ride.driver, "driver"):
                ride.driver.driver.set_available()
            notify_rider(ride.id, {
                "type": "ride_update", "event": "cancelled", "ride_id": ride.id,
                "message": "This ride was cancelled. The passenger's account was suspended.",
            })

    def _resolve_other_driver_rides(self, user, exclude_ride_id):
        """Accepted rides reopen for another driver; started rides are ended."""
        others = RideRequest.objects.filter(
            driver=user, status__in=["accepted", "started"]
        ).exclude(id=exclude_ride_id)
        for ride in others:
            if ride.status == "accepted":
                ride.driver = None
                ride.status = "pending"
                ride.accepted_at = None
                ride.pending_alert_sent_at = None
                ride.save(update_fields=["driver", "status", "accepted_at", "pending_alert_sent_at"])
                notify_rider(ride.id, {
                    "type": "ride_update", "event": "driver_cancelled", "ride_id": ride.id,
                    "message": "Your driver's account was suspended. We're finding you another one.",
                })
                online_ids = list(User.objects.filter(
                    driver__is_online=True, driver__is_approved=True
                ).exclude(id=user.id).values_list("id", flat=True))
                notify_driver_pool(
                    {"type": "new_ride_request", "ride_id": ride.id, "message": "A ride is now available"},
                    push_to_user_ids=online_ids,
                )
            else:
                ride.status = "cancelled"
                ride.cancelled_at = timezone.now()
                ride.save(update_fields=["status", "cancelled_at"])
                notify_rider(ride.id, {
                    "type": "ride_update", "event": "cancelled", "ride_id": ride.id,
                    "message": "Your trip was cancelled. Your driver's account was suspended. Contact support.",
                })

    @admin.action(description="Ban the rider on selected dispute(s)")
    def ban_rider(self, request, queryset):
        banned = 0
        for dispute in queryset:
            user = dispute.ride.passenger
            if user.is_active:
                user.is_active = False
                user.save(update_fields=["is_active"])
                self._cancel_other_active_rides(user, dispute.ride_id)
                banned += 1
            if dispute.status == "open":
                self._close(dispute, "resolved", "Rider banned by admin.")
        self.message_user(request, f"Banned {banned} rider account(s). They're logged out immediately.")

    @admin.action(description="Ban the driver on selected dispute(s)")
    def ban_driver(self, request, queryset):
        banned = 0
        for dispute in queryset:
            user = dispute.ride.driver
            if not user or not user.is_active:
                continue
            user.is_active = False
            user.save(update_fields=["is_active"])
            self._resolve_other_driver_rides(user, dispute.ride_id)
            banned += 1
            # Clear only a report/block; never reset a ride that's already paid.
            ride = dispute.ride
            if ride.payment_status in ("reported", "disputed"):
                ride.payment_status = "pending"
                ride.save(update_fields=["payment_status"])
            if dispute.status == "open":
                self._close(dispute, "resolved", "Driver banned by admin.")
        self.message_user(request, f"Banned {banned} driver account(s). They're logged out immediately.")


@admin.register(DriverPayout)
class DriverPayoutAdmin(admin.ModelAdmin):
    """One row per card-paid ride. Money normally moves in the weekly batch;
    "Retry transfer" pays a single ride off-cycle."""

    list_display = ["id", "ride", "driver_name", "amount", "platform_fee", "status",
                    "batch", "bank_details", "created_at", "paid_at"]
    list_filter = ["status"]
    search_fields = ["driver__full_name", "driver__account_number", "ride__id"]
    readonly_fields = ["driver", "ride", "amount", "platform_fee", "created_at",
                       "bank_details", "paystack_reference", "batch"]
    actions = ["retry_transfer", "mark_as_paid", "mark_as_processing", "mark_as_failed",
               "run_weekly_payout_now"]
    ordering = ["-created_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("driver", "ride")

    @admin.display(description="Driver")
    def driver_name(self, obj):
        return obj.driver.full_name

    @admin.display(description="Bank details")
    def bank_details(self, obj):
        d = obj.driver
        return f"{d.bank_name}, {d.account_number} ({d.account_holder_name})"

    @admin.action(description="Retry transfer via Paystack")
    def retry_transfer(self, request, queryset):
        retried = 0
        for payout in queryset.filter(status__in=["pending", "failed"]):
            initiate_transfer_for_payout(payout)
            retried += 1
        self.message_user(request, f"Retried {retried} transfer(s). Check status after a moment.")

    @admin.action(description="Mark selected payouts as paid (after sending the transfer yourself)")
    def mark_as_paid(self, request, queryset):
        updated = 0
        for payout in queryset.exclude(status="paid"):
            payout.status = "paid"
            payout.paid_at = timezone.now()
            payout.save(update_fields=["status", "paid_at"])
            updated += 1
        self.message_user(request, f"Marked {updated} payout(s) as paid.")

    @admin.action(description="Mark selected payouts as processing")
    def mark_as_processing(self, request, queryset):
        updated = queryset.exclude(status="paid").update(status="processing")
        self.message_user(request, f"Marked {updated} payout(s) as processing.")

    @admin.action(description="Mark selected payouts as failed")
    def mark_as_failed(self, request, queryset):
        updated = queryset.exclude(status="paid").update(status="failed")
        self.message_user(request, f"Marked {updated} payout(s) as failed.")

    @admin.action(description="▶ Run this week's payout now (ignores selection)")
    def run_weekly_payout_now(self, request, queryset):
        """Pays every driver's un-batched earnings, whatever rows are selected."""
        result = run_weekly_payouts()
        self.message_user(
            request,
            f"Weekly payout run complete. {result['batches_created']} driver batch(es) created. "
            "Check Weekly Payout Batches for status.",
        )


@admin.register(WeeklyPayoutBatch)
class WeeklyPayoutBatchAdmin(admin.ModelAdmin):
    """One row per driver per weekly run. Needs attention only if a transfer fails."""

    list_display = ["id", "driver_name", "amount", "status", "period_start", "period_end",
                    "bank_details", "created_at", "paid_at"]
    list_filter = ["status"]
    search_fields = ["driver__full_name", "driver__account_number"]
    readonly_fields = ["driver", "period_start", "period_end", "amount", "created_at",
                       "bank_details", "paystack_reference"]
    actions = ["retry_transfer", "mark_as_paid", "mark_as_failed"]
    ordering = ["-created_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("driver")

    @admin.display(description="Driver")
    def driver_name(self, obj):
        return obj.driver.full_name

    @admin.display(description="Bank details")
    def bank_details(self, obj):
        d = obj.driver
        return f"{d.bank_name}, {d.account_number} ({d.account_holder_name})"

    @admin.action(description="Retry transfer via Paystack")
    def retry_transfer(self, request, queryset):
        retried = 0
        for batch in queryset.filter(status__in=["pending", "failed"]):
            initiate_transfer_for_batch(batch)
            retried += 1
        self.message_user(request, f"Retried {retried} batch transfer(s). Check status after a moment.")

    @admin.action(description="Mark selected batches as paid (after sending the transfer yourself)")
    def mark_as_paid(self, request, queryset):
        updated = 0
        for batch in queryset.exclude(status="paid"):
            batch.status = "paid"
            batch.paid_at = timezone.now()
            batch.save(update_fields=["status", "paid_at"])
            batch.payouts.update(status="paid", paid_at=batch.paid_at)
            updated += 1
        self.message_user(request, f"Marked {updated} batch(es) as paid (and every ride-level payout under them).")

    @admin.action(description="Mark selected batches as failed")
    def mark_as_failed(self, request, queryset):
        updated = queryset.exclude(status="paid").update(status="failed")
        self.message_user(request, f"Marked {updated} batch(es) as failed.")


class ReadOnlyLogAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(CashDebtEntry)
class CashDebtEntryAdmin(ReadOnlyLogAdmin):
    """Audit trail behind Driver.cash_debt. Created automatically."""

    list_display = ["id", "driver", "entry_type", "amount", "ride", "created_at"]
    list_filter = ["entry_type"]
    search_fields = ["driver__full_name"]
    readonly_fields = ["driver", "ride", "entry_type", "amount", "note", "created_at"]
    ordering = ["-created_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("driver", "ride")


@admin.register(RiderPaymentInstrument)
class RiderPaymentInstrumentAdmin(ReadOnlyLogAdmin):
    """Cards each rider has used. Delete a row if a card moves to a different person."""

    list_display = ["id", "rider", "fingerprint", "created_at"]
    search_fields = ["rider__full_name", "fingerprint"]
    readonly_fields = ["rider", "fingerprint", "created_at"]
    ordering = ["-created_at"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("rider")