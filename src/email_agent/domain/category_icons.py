"""Supported local category icon identifiers."""

# Descriptions describe glyphs, not category-to-icon classification rules.
CATEGORY_ICON_LIBRARY = {
    'message-circle':'Conversation bubble', 'shield':'Protective shield',
    'plane':'Airplane', 'receipt':'Itemized receipt', 'briefcase':'Work briefcase',
    'graduation-cap':'Graduation cap', 'megaphone':'Announcement megaphone',
    'folder-open':'Generic open folder; use only when no specific glyph fits',
    'bell':'Notification bell', 'heart-pulse':'Heart with pulse',
    'file-text':'Text document', 'calendar-days':'Calendar', 'wallet':'Wallet',
    'package':'Parcel', 'book-open':'Open book', 'building-2':'Office building',
    'cpu':'Computer processor', 'code-2':'Programming brackets', 'cloud':'Cloud',
    'key-round':'Access key', 'users':'Group of people',
    'clipboard-list':'Checklist', 'truck':'Delivery truck',
    'shopping-bag':'Shopping bag', 'flask-conical':'Laboratory flask',
    'landmark':'Institutional building', 'life-buoy':'Support life buoy',
    'map-pin':'Location pin', 'settings':'Settings gear', 'gift':'Wrapped gift',
    'newspaper':'Newspaper', 'folder-kanban':'Project board',
}
ALLOWED_CATEGORY_ICONS = frozenset(CATEGORY_ICON_LIBRARY)

DEFAULT_CATEGORY_ICON = "folder-open"

BUILTIN_CATEGORY_ICONS = {
    "bills": "receipt",
    "orders": "package",
    "job_applications": "briefcase",
    "university": "graduation-cap",
    "promotions": "megaphone",
    "other": "folder-open",
    "security": "shield",
    "travel": "plane",
    "scholarships": "graduation-cap",
}


def validate_category_icon(icon_key: str) -> str:
    if icon_key not in ALLOWED_CATEGORY_ICONS:
        raise ValueError("Unsupported category icon")
    return icon_key


def default_category_icon(category_id: str) -> str:
    return BUILTIN_CATEGORY_ICONS.get(
        category_id, DEFAULT_CATEGORY_ICON
    )
