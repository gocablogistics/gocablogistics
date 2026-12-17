"""Jazzmin config for the GoCab admin. In base.py: from .jazzmin_settings import *"""

APP = "gocabapp"  # change if your app label differs

JAZZMIN_SETTINGS = {
    "site_title": "GoCab Admin",
    "site_header": "GoCab",
    "site_brand": "GoCab",
    "welcome_sign": "Sign in to GoCab operations",
    "copyright": "GoCab Services",
    # "site_logo": "img/gocab-logo.png",  # uncomment once the file is in static/

    "search_model": [f"{APP}.RideRequest", "auth.User"],

    "topmenu_links": [
        {"name": "Dashboard", "url": "admin:index", "permissions": ["auth.view_user"]},
        {"name": "Pending drivers", "url": "/admin/gocabapp/driver/?is_approved__exact=0",
         "permissions": [f"{APP}.view_driver"]},
        {"name": "Open disputes", "url": "/admin/gocabapp/paymentdispute/?status__exact=open",
         "permissions": [f"{APP}.view_paymentdispute"]},
        {"name": "Failed payouts", "url": "/admin/gocabapp/weeklypayoutbatch/?status__exact=failed",
         "permissions": [f"{APP}.view_weeklypayoutbatch"]},
    ],

    "show_sidebar": True,
    "navigation_expanded": True,
    "order_with_respect_to": [
        APP,
        f"{APP}.RideRequest",
        f"{APP}.Driver",
        f"{APP}.Rider",
        f"{APP}.PaymentDispute",
        f"{APP}.DriverPayout",
        f"{APP}.WeeklyPayoutBatch",
        f"{APP}.CashDebtEntry",
        f"{APP}.RiderPaymentInstrument",
        f"{APP}.Notification",
        "auth",
    ],

    "icons": {
        "auth": "fas fa-users-cog",
        "auth.user": "fas fa-user",
        "auth.group": "fas fa-users",
        APP: "fas fa-taxi",
        f"{APP}.riderequest": "fas fa-route",
        f"{APP}.driver": "fas fa-id-card",
        f"{APP}.rider": "fas fa-user-friends",
        f"{APP}.paymentdispute": "fas fa-gavel",
        f"{APP}.driverpayout": "fas fa-money-bill-wave",
        f"{APP}.weeklypayoutbatch": "fas fa-calendar-check",
        f"{APP}.cashdebtentry": "fas fa-book",
        f"{APP}.riderpaymentinstrument": "fas fa-credit-card",
        f"{APP}.notification": "fas fa-bell",
    },

    "dashboard_counts": [
        f"{APP}.RideRequest", f"{APP}.Driver", f"{APP}.Rider", f"{APP}.PaymentDispute",
    ],

    "changeform_format": "horizontal_tabs",
    "changeform_format_overrides": {
        f"{APP}.riderequest": "collapsible",
        "auth.user": "horizontal_tabs",
    },
    "related_modal_active": False,
    "show_ui_builder": False,   # set True locally to try themes
    "show_theme_chooser": False,
}

JAZZMIN_UI_TWEAKS = {
    "theme": "default",
    # AdminLTE 3 / Bootstrap 4 classes — the only values jazzmin 3.0.1
    # understands. "bg-body-secondary", "primary" and "sidebar_theme" are
    # not jazzmin tweak keys (silently ignored), so the sidebar fell back
    # to an unstyled class.
    "sidebar": "sidebar-dark-primary",
    "navbar_fixed": True,
    "actions_sticky_top": True,
}