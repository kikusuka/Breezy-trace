"""View registry: tab order, titles and the constants every mixin shares."""

from breezy_trace.ui import copy as ui_copy

# (view id, tab label, short tab label for narrow terminals, panel title)
TABS = ui_copy.TABS
VIEW_TITLES = {view: title for view, _label, _short, title in TABS}
VIEW_TITLES.update(ui_copy.EXTRA_VIEW_TITLES)
ASYNC_VIEWS = frozenset({"overview", "git", "activity", "code"})
COLUMN_VIEWS = ("overview", "metrics")

NARROW_WIDTH = 80
WIDE_WIDTH = 100
HISTORY_DAYS = 84
LIST_WIDTH = 42
METRICS_TTL_SECONDS = 120
