import asyncio
import gzip
import hashlib
import importlib
import inspect
import json
import re
import sys
from datetime import datetime
from inspect import signature
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import ipywidgets
import nbformat
import pytest
import traitlets as t
from nbclient import NotebookClient

import anylumino
from anylumino import astryx as ax
from anylumino import common
from anylumino import (
    AccordionPanel,
    BoxPanel,
    CommandPalette,
    ComponentWidget,
    DatePicker,
    DatetimePicker,
    GridPanel,
    HBox,
    DockPanel,
    LayoutWidget,
    MenuBar,
    ResponsivePanel,
    ScrollBox,
    SplitPanel,
    StackedPanel,
    TabPanel,
    TextWidget,
    Toolbar,
    VBox,
)
from anylumino.astryx import data
from anylumino.common import static_asset


def _asset_path(asset: object) -> Path:
    path = asset if isinstance(asset, Path) else getattr(asset, "_path", None)
    assert isinstance(path, Path)

    return path


def test_tab_panel_serializes_child_widgets_as_anywidget_refs() -> None:
    first = TextWidget("First")
    second = TextWidget("Second")

    panel = TabPanel([first, second], titles=["One", "Two"], selected_index=1)

    assert panel.get_state(
        key=["widgets", "child_keys", "titles", "selected_index"]
    ) == {
        "widgets": [f"anywidget:{first.model_id}", f"anywidget:{second.model_id}"],
        "child_keys": ["widget-1", "widget-2"],
        "titles": ["One", "Two"],
        "selected_index": 1,
    }


def test_layout_widgets_share_public_base_class() -> None:
    panels = [
        TabPanel({"child": TextWidget("Child")}),
        BoxPanel({"child": TextWidget("Child")}),
        HBox({"child": TextWidget("Child")}),
        VBox({"child": TextWidget("Child")}),
        ScrollBox({"child": TextWidget("Child")}),
        SplitPanel({"child": TextWidget("Child")}),
        DockPanel({"child": TextWidget("Child")}),
        AccordionPanel({"child": TextWidget("Child")}),
        StackedPanel({"child": TextWidget("Child")}),
        GridPanel({"child": TextWidget("Child")}),
        ResponsivePanel({"child": TextWidget("Child")}),
    ]

    assert [isinstance(panel, LayoutWidget) for panel in panels] == [True] * len(panels)
    assert [panel["child"].value for panel in panels] == ["Child"] * len(panels)


def test_text_widget_uses_value_without_text_alias() -> None:
    widget = TextWidget("Status")

    widget.value = "Updated"

    assert widget.value == "Updated"
    assert widget.get_state(key=["value"]) == {"value": "Updated"}
    with pytest.raises(AttributeError):
        _ = widget.text


def test_tab_panel_size_inputs_are_normalized_to_css_values() -> None:
    panel = TabPanel([TextWidget("Only")], width=0.5, height=240)

    assert panel.width == "50%"
    assert panel.height == "240px"


def test_tab_panel_is_resizable_by_default() -> None:
    panel = TabPanel()

    assert panel.resizable is True


def test_composed_widget_resizing_can_be_disabled() -> None:
    panel = SplitPanel([TextWidget("A"), TextWidget("B")], resizable=False)

    assert panel.resizable is False


def test_layout_widgets_can_fit_content() -> None:
    panel = VBox({"child": TextWidget("Child")}, fit_content=True)

    assert panel.fit_content is True
    assert panel.get_state(key=["fit_content"]) == {"fit_content": True}


def test_dict_children_use_keys_as_default_titles() -> None:
    first = TextWidget("First")
    second = TextWidget("Second")

    panel = TabPanel({"price": first, "volume": second})

    assert panel.child_keys == ["price", "volume"]
    assert panel.titles == ["price", "volume"]
    assert panel["price"] is first
    assert panel.get_widget("volume") is second


def test_dict_children_accept_title_mapping() -> None:
    first = TextWidget("First")
    second = TextWidget("Second")

    panel = SplitPanel(
        {"price": first, "volume": second},
        titles={"price": "Price", "volume": "Volume"},
    )

    assert panel.child_keys == ["price", "volume"]
    assert panel.titles == ["Price", "Volume"]


def test_list_children_accept_explicit_keys() -> None:
    first = TextWidget("First")
    second = TextWidget("Second")

    panel = GridPanel([first, second], keys=["left", "right"])

    assert panel.child_keys == ["left", "right"]
    assert panel.get_index("right") == 1
    assert panel.get_key(0) == "left"


def test_widget_keys_must_be_unique() -> None:
    with pytest.raises(ValueError, match="widget keys must be unique"):
        TabPanel([TextWidget("A"), TextWidget("B")], keys=["same", "same"])


def test_keyed_selection_tracks_selected_child() -> None:
    first = TextWidget("First")
    second = TextWidget("Second")
    panel = TabPanel({"first": first, "second": second})

    panel.select_key("second")

    assert panel.selected_index == 1
    assert panel.selected_key == "second"
    assert panel.selected_widget is second
    assert panel.selected_owner is second


def test_keyed_mutation_methods_add_rename_and_remove_children() -> None:
    panel = TabPanel()
    child = TextWidget("Price")

    panel.add("price", child, title="Price", select=True)
    panel.rename_widget("price", "Main price")
    removed = panel.remove_widget("price")

    assert removed is child
    assert panel.widgets == []
    assert panel.child_keys == []
    assert panel.titles == []
    assert panel.selected_index == 0


@pytest.mark.parametrize("panel_type", [TabPanel, StackedPanel])
@pytest.mark.parametrize(
    "removed_key, selected_key",
    [("first", "second"), ("second", "third"), ("third", "second")],
)
def test_removing_a_child_preserves_selection(
    panel_type: type[LayoutWidget], removed_key: str, selected_key: str,
) -> None:
    children = {key: TextWidget(key) for key in ("first", "second", "third")}
    panel = panel_type(children)
    panel.select_key("second")

    removed = panel.remove_widget(removed_key)

    assert removed is children[removed_key]
    assert panel.selected_key == selected_key
    assert panel.selected_widget is children[selected_key]
    assert panel.selected_owner is children[selected_key]


@pytest.mark.parametrize("panel_type", [TabPanel, StackedPanel])
def test_replacing_children_preserves_selection_by_identity(panel_type: type[LayoutWidget]) -> None:
    children = {key: TextWidget(key) for key in ("first", "second", "third")}
    panel = panel_type(children)
    panel.select_key("second")

    panel.widgets = [children["third"], children["first"], children["second"]]

    assert panel.child_keys == ["third", "first", "second"]
    assert panel.selected_index == 2
    assert panel.selected_widget is children["second"]


@pytest.mark.parametrize("panel_type", [TabPanel, StackedPanel])
def test_replacing_children_clamps_selection(panel_type: type[LayoutWidget]) -> None:
    panel = panel_type({"first": TextWidget("First"), "second": TextWidget("Second")})
    panel.select_key("second")
    remaining = panel["first"]

    panel.widgets = [remaining]

    assert panel.child_keys == ["first"]
    assert panel.selected_index == 0
    assert panel.selected_widget is remaining


def test_wrapper_children_keep_owner_and_render_widget_separate() -> None:
    class ChartWrapper:
        def __init__(self) -> None:
            self.widget = TextWidget("Chart")
            self.calls: list[str] = []

        def fit(self) -> str:
            self.calls.append("fit")

            return "fit-ok"

    wrapper = ChartWrapper()
    panel = TabPanel({"chart": wrapper})

    assert panel.get_widget("chart") is wrapper.widget
    assert panel.get_owner("chart") is wrapper
    assert panel["chart"] is wrapper
    assert panel.call_owner("chart", "fit") == "fit-ok"
    assert wrapper.calls == ["fit"]


def test_tab_panel_requires_matching_titles() -> None:
    with pytest.raises(ValueError, match="titles must be empty"):
        TabPanel([TextWidget("Only")], titles=["One", "Two"])


def test_tab_panel_rejects_non_widget_children() -> None:
    panel = TabPanel()

    with pytest.raises(t.TraitError):
        panel.widgets = ["not a widget"]


def test_add_tab_appends_widget_and_title() -> None:
    panel = TabPanel()
    child = TextWidget("Added")

    panel.add_tab(child, "Added tab")

    assert panel.widgets == [child]
    assert panel.titles == ["Added tab"]


def test_add_tab_can_select_appended_widget() -> None:
    first = TextWidget("First")
    panel = TabPanel([first], titles=["First"])
    child = TextWidget("Added")

    panel.add_tab(child, "Added tab", select=True)

    assert panel.widgets == [first, child]
    assert panel.titles == ["First", "Added tab"]
    assert panel.selected_index == 1


def test_box_panel_exposes_lumino_direction_and_stretches() -> None:
    panel = BoxPanel(
        [TextWidget("Left"), TextWidget("Right")],
        direction="top-to-bottom",
        stretches=[1, 3],
        height=0.5,
    )

    assert panel.layout_kind == "box"
    assert panel.direction == "top-to-bottom"
    assert panel.stretches == [1, 3]
    assert panel.height == "50%"


def test_vbox_uses_vertical_box_direction() -> None:
    panel = VBox([TextWidget("Top")])

    assert panel.direction == "top-to-bottom"


def test_hbox_scroll_defaults_to_horizontal_axis() -> None:
    panel = HBox([TextWidget("A"), TextWidget("B")], scroll=True)

    assert panel.scroll_x is True
    assert panel.scroll_y is False
    assert panel.child_min_width == "220px"
    assert panel.child_min_height == "0px"


def test_vbox_scroll_defaults_to_vertical_axis() -> None:
    panel = VBox([TextWidget("A"), TextWidget("B")], scroll=True)

    assert panel.scroll_x is False
    assert panel.scroll_y is True
    assert panel.child_min_width == "0px"
    assert panel.child_min_height == "44px"


def test_box_panel_scroll_axes_and_child_min_sizes_can_be_overridden() -> None:
    panel = HBox(
        [TextWidget("A"), TextWidget("B")],
        scroll=True,
        scroll_y=True,
        child_min_width=180,
        child_min_height=72,
    )

    assert panel.scroll_x is True
    assert panel.scroll_y is True
    assert panel.child_min_width == "180px"
    assert panel.child_min_height == "72px"


def test_scroll_box_is_vertical_and_scrollable_by_default() -> None:
    panel = ScrollBox([TextWidget("A"), TextWidget("B")])

    assert panel.direction == "top-to-bottom"
    assert panel.scroll_x is False
    assert panel.scroll_y is True
    assert panel.height == "420px"


def test_split_panel_tracks_orientation_and_sizes() -> None:
    panel = SplitPanel(
        [TextWidget("A"), TextWidget("B")],
        orientation="vertical",
        sizes=[0.25, 0.75],
    )

    assert panel.layout_kind == "split"
    assert panel.orientation == "vertical"
    assert panel.sizes == [0.25, 0.75]


def test_dock_panel_tracks_dock_mode() -> None:
    panel = DockPanel([TextWidget("A"), TextWidget("B")], mode="tab-after")

    assert panel.layout_kind == "dock"
    assert panel.mode == "tab-after"


def test_accordion_panel_is_a_composed_layout() -> None:
    panel = AccordionPanel([TextWidget("A")], titles=["Section"])

    assert panel.layout_kind == "accordion"
    assert panel.titles == ["Section"]


def test_stacked_panel_selection_can_change() -> None:
    panel = StackedPanel([TextWidget("A"), TextWidget("B")])

    panel.select(1)

    assert panel.selected_index == 1


def test_grid_panel_accepts_cell_areas() -> None:
    panel = GridPanel(
        [TextWidget("A"), TextWidget("B")],
        columns="2fr 1fr",
        rows="1fr",
        gap=10,
        areas=[{"column": "1 / 2"}, {"column": "2 / 3"}],
    )

    assert panel.layout_kind == "grid"
    assert panel.columns == "2fr 1fr"
    assert panel.gap == "10px"
    assert panel.areas == [{"column": "1 / 2"}, {"column": "2 / 3"}]


def test_responsive_panel_tracks_breakpoint_and_directions() -> None:
    panel = ResponsivePanel(
        [TextWidget("A"), TextWidget("B")],
        breakpoint=640,
        wide_direction="left-to-right",
        narrow_direction="top-to-bottom",
    )

    assert panel.layout_kind == "responsive"
    assert panel.breakpoint == 640
    assert panel.wide_direction == "left-to-right"
    assert panel.narrow_direction == "top-to-bottom"


def test_action_widget_invokes_registered_callback() -> None:
    calls = []
    toolbar = Toolbar(
        [{"id": "reset", "label": "Reset"}],
        callbacks={"reset": lambda action_id: calls.append(action_id)},
    )

    toolbar._handle_frontend_event(toolbar, {"type": "activate", "id": "reset"}, None)

    assert calls == ["reset"]


def test_menubar_and_command_palette_store_actions() -> None:
    menu_actions = [
        {
            "label": "Chart",
            "items": [
                {"id": "new", "label": "New chart", "icon": "AddContent"},
            ],
        },
    ]
    palette_actions = [
        {
            "id": "fit",
            "label": "Fit chart",
            "category": "Chart",
            "icon": "FullScreen",
        },
    ]
    menu = MenuBar(menu_actions)
    palette = CommandPalette(palette_actions)

    assert menu.action_kind == "menubar"
    assert menu.actions == menu_actions
    assert palette.action_kind == "command_palette"
    assert palette.actions == palette_actions


def test_date_controls_use_native_family() -> None:
    assert DatePicker().control_family == "native"


def test_widget_frontend_assets_are_lazy_paths() -> None:
    assert _asset_path(TabPanel._esm).parent.name == "layout"
    assert _asset_path(TextWidget._esm).parent.name == "layout"
    assert _asset_path(DatePicker._esm).name == "native_control_widget.loader.js"
    assert _asset_path(DatePicker._bundle).name == "native_control_widget.bundle.js.gz"
    assert _asset_path(DatePicker._esm).parent.name == "controls"
    assert _asset_path(DatePicker._css).name == "native_control_widget.css"
    assert _asset_path(ax.Widget._esm).name == "astryx_widget.loader.js"
    assert _asset_path(ax.Widget._bundle).name == "astryx_widget.bundle.js.gz"
    assert _asset_path(ax.Widget._esm).parent.name == "astryx"
    assert _asset_path(ax.Widget._css).name == "astryx_widget.bundle.css"


def test_spectrum_namespace_is_removed() -> None:
    assert "spectrum" not in anylumino.__all__
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("anylumino.spectrum")


def test_missing_static_asset_is_import_safe_until_loaded() -> None:
    asset = static_asset("__missing_anylumino_asset__.js")

    assert _asset_path(asset).name == "__missing_anylumino_asset__.js"
    with pytest.raises(FileNotFoundError, match="npm run build"):
        str(asset)


def test_datetime_picker_preserves_iso_precision() -> None:
    picker = DatetimePicker(value=datetime(2026, 6, 4, 12, 30, 15, 123456))

    assert picker.value == "2026-06-04T12:30:15.123456"


def test_astryx_widgets_share_generic_component_base() -> None:
    widgets = [
        ax.Button("Run", variant="primary"),
        ax.TextInput(value="AAPL", label="Symbol", placeholder="Ticker"),
        ax.Component("Badge", label="Live", props={"variant": "success"}),
        ax.Stack({"button": ax.Button("Run")}, direction="horizontal", gap=1),
    ]

    assert [isinstance(widget, ComponentWidget) for widget in widgets] == [True] * len(
        widgets
    )
    assert [isinstance(widget, ax.Widget) for widget in widgets] == [True] * len(
        widgets
    )
    assert widgets[0].component_family == "astryx"
    assert widgets[0].component_name == "Button"
    assert widgets[0].label == "Run"
    assert widgets[0].variant == "primary"
    assert widgets[1].component_name == "TextInput"
    assert widgets[1].value == "AAPL"
    assert widgets[1].props == {"placeholder": "Ticker"}
    assert widgets[2].props == {"variant": "success"}


def test_astryx_useful_props_are_named_and_keep_the_escape_hatch() -> None:
    text = ax.Text(
        "P&L",
        text_type="supporting",
        color="secondary",
        weight="semibold",
        max_lines=1,
        data_attribute="kept",
    )
    params = signature(ax.Text).parameters

    assert [
        name for name in ("text_type", "color", "weight", "max_lines") if name in params
    ] == [
        "text_type",
        "color",
        "weight",
        "max_lines",
    ]
    assert "data-testid" not in params
    assert params["props"].kind.name == "VAR_KEYWORD"
    assert text.props == {
        "data_attribute": "kept",
        "type": "supporting",
        "color": "secondary",
        "weight": "semibold",
        "maxLines": 1,
    }


def test_astryx_classes_live_in_named_family_modules() -> None:
    assert ax.Widget.__module__ == "anylumino.astryx.base"
    assert ax.Text.__module__ == "anylumino.astryx.inputs"
    assert ax.Stack.__module__ == "anylumino.astryx.surfaces"
    assert ax.Table.__module__ == "anylumino.astryx.data"


def test_astryx_wrappers_do_not_swallow_shared_widget_arguments() -> None:
    brand = ax.Brand("desk", **{"color-accent": "#0057b8"})
    button = ax.Button("Run", color_mode="dark")
    heading = ax.Heading("Orders", brand=brand)
    card = ax.ClickableCard(label="Open", isDisabled=True)

    assert button.color_mode == "dark"
    assert "color_mode" not in button.props
    assert heading.brand == brand
    assert "brand" not in heading.props
    assert card.disabled is True


def test_astryx_component_rejects_unknown_names_and_preserves_data_props() -> None:
    component = ax.Component("List", props={"items": ["one"], "density": "compact"})

    assert component.props == {"items": ["one"], "density": "compact"}
    with pytest.raises(ValueError, match="unknown Astryx component 'Stak'"):
        ax.Component("Stak")


def test_astryx_open_state_and_action_payloads_are_synchronized() -> None:
    dialog = ax.Dialog(open=True)
    actions = []
    menu = ax.DropdownMenu(
        [{"label": "Export", "value": "export"}],
        label="Actions",
        action_callbacks=[lambda widget, action: actions.append((widget, action))],
    )

    assert dialog.is_open is True
    dialog.hide()
    assert dialog.is_open is False
    menu._handle_frontend_message(menu, {"type": "open", "is_open": False}, None)
    assert menu.is_open is False
    menu._handle_frontend_message(menu, {"type": "click", "value": "export"}, None)
    assert menu.last_action == "export"
    assert actions == [(menu, "export")]


def test_astryx_wrappers_cover_notebook_safe_component_families() -> None:
    rows = [
        {"id": "a", "symbol": "AAPL", "status": "Live"},
        {"id": "m", "symbol": "MSFT", "status": "Paused"},
    ]
    widgets = [
        ax.Text("Overview"),
        ax.Heading("Orders", level=3),
        ax.Badge("Live", variant="success"),
        ax.TextArea(value="Notes", label="Notes", rows=4),
        ax.NumberInput(value=25, label="Limit", min=0, max=100),
        ax.Slider(value=42, label="Risk", min=0, max=100),
        ax.ToggleButton(value=True, label="Pinned"),
        ax.Selector(
            [("Latency", "latency"), ("Volume", "volume")],
            value="latency",
            label="Metric",
        ),
        ax.MultiSelector(["Bid", "Ask", "Last"], value=["Bid", "Last"], label="Fields"),
        ax.TabList(["Summary", "Orders", "Fills"], value="Summary"),
        ax.SegmentedControl(["Compact", "Detailed"], value="Compact", label="Density"),
        ax.RadioList(["Auto", "Manual"], value="Auto", label="Mode"),
        ax.CheckboxList(["Quotes", "Trades"], value=["Quotes"], label="Streams"),
        ax.Table(rows, {"symbol": "Symbol", "status": "Status"}),
        ax.Card({"body": ax.Text("Card body")}),
        ax.AvatarGroup(["Ada", "Grace"], overflow_count=1),
        ax.FormLayout({"symbol": ax.TextInput(value="AAPL", label="Symbol")}),
        ax.Field(
            ax.TextInput(value="MSFT", label="Symbol", label_hidden=True),
            label="Field symbol",
        ),
        ax.InputGroup(
            ax.NumberInput(value=10, label="Qty", label_hidden=True),
            label="Quantity",
            suffix="sh",
        ),
        ax.Calendar("2026-07-09"),
        ax.FileInput(label="Upload", accept=".csv"),
        ax.StatusDot("Connected", variant="success"),
        ax.ProgressBar(55, label="Progress", variant="success"),
        ax.EmptyState(
            "No orders", description="The selected account has no open orders."
        ),
        ax.Banner("Market data connected", status="success"),
        ax.Code("symbol"),
        ax.CodeBlock("print('ready')", language="python"),
        ax.Outline([{"id": "summary", "label": "Summary", "level": 1}]),
        ax.TreeList(
            [
                {
                    "id": "src",
                    "label": "src",
                    "isExpanded": True,
                    "children": [{"id": "app", "label": "app.py"}],
                }
            ]
        ),
        ax.DropdownMenu(
            ["Refresh", {"label": "Export", "value": "export"}], label="Actions"
        ),
        ax.MoreMenu(["Edit", "Delete"]),
        ax.Tooltip("Run cell", ax.Button("Run")),
        ax.HoverCard(ax.Text("Preview"), ax.Button("Preview")),
        ax.Popover(ax.Text("Settings"), ax.Button("Open"), label="Settings"),
        ax.Typeahead(["AAPL", "MSFT"], value="AAPL", label="Symbol"),
        ax.Tokenizer(["Bid", "Ask", "Last"], value=["Bid", "Ask"], label="Fields"),
        ax.CommandPalette([{"id": "refresh", "label": "Refresh"}], value="refresh"),
        ax.Dialog(ax.Text("Inline dialog")),
        ax.AlertDialog("Confirm", "Continue?", action_label="Continue"),
    ]

    assert [isinstance(widget, ComponentWidget) for widget in widgets] == [True] * len(
        widgets
    )
    assert [isinstance(widget, ax.Widget) for widget in widgets] == [True] * len(
        widgets
    )
    assert widgets[1].component_name == "Heading"
    assert widgets[1].props == {"level": 3}
    assert widgets[3].component_name == "TextArea"
    assert widgets[7].props["options"] == [
        {"label": "Latency", "value": "latency"},
        {"label": "Volume", "value": "volume"},
    ]
    assert widgets[9].props["items"] == ["Summary", "Orders", "Fills"]
    assert widgets[13].rows == rows
    assert widgets[13].props["columns"] == [
        {
            "key": "symbol",
            "header": "Symbol",
            "width": {"kind": "proportional", "value": 1},
        },
        {
            "key": "status",
            "header": "Status",
            "width": {"kind": "proportional", "value": 1},
        },
    ]
    assert widgets[14].child_keys == ["body"]
    assert widgets[15].component_name == "AvatarGroup"
    assert widgets[16].component_name == "FormLayout"
    assert (widgets[17].label, "label" in widgets[17].props) == ("Field symbol", False)
    assert widgets[18].props["suffix"] == "sh"
    assert widgets[19].component_name == "Calendar"
    assert widgets[20].component_name == "FileInput"
    assert widgets[29].props["items"][1]["value"] == "export"
    assert widgets[32].child_keys == ["trigger", "content"]
    assert widgets[33].child_keys == ["trigger", "content"]
    assert widgets[34].component_name == "Typeahead"
    assert widgets[34].props["items"][0] == {"id": "AAPL", "label": "AAPL"}
    assert widgets[35].value == ["Bid", "Ask"]
    assert widgets[36].component_name == "CommandPalette"
    assert widgets[37].props["isInline"] is True
    assert widgets[38].props["actionLabel"] == "Continue"


def test_astryx_lightbox_toggle_group_and_overlay_adapt_native_props() -> None:
    lightbox = ax.Lightbox(
        [
            {"src": "first.jpg", "alt": "First chart", "caption": "Daily view"},
            {"src": "clip.mp4", "alt": "Market replay", "type": "video"},
        ],
        open=True,
        index=1,
        zoom=True,
        auto_play=True,
    )
    toggle_group = ax.ToggleButtonGroup(
        [("Grid", "grid"), {"label": "List", "value": "list", "disabled": True}],
        value="grid",
        label="View mode",
        size="sm",
    )
    multiple_group = ax.ToggleButtonGroup(
        ["Bold", "Italic"],
        value="Bold",
        label="Formatting",
        selection_mode="multiple",
        orientation="vertical",
    )
    base = ax.Card(ax.Text("Preview"))
    action = ax.Button("Quick view")
    overlay = ax.Overlay(
        base,
        action,
        show_on="hover-or-focus",
        open=False,
        scrim="light",
        position="bottom",
        align="center",
    )

    assert lightbox.component_name == "Lightbox"
    assert lightbox.is_open is True
    assert lightbox.value == 1
    assert lightbox.props == {
        "media": [
            {"src": "first.jpg", "alt": "First chart", "caption": "Daily view"},
            {"src": "clip.mp4", "alt": "Market replay", "type": "video"},
        ],
        "isOpen": True,
        "hasZoom": True,
        "hasAutoPlay": True,
    }
    assert toggle_group.value == "grid"
    assert toggle_group.props == {
        "items": [
            {"label": "Grid", "value": "grid"},
            {"label": "List", "value": "list", "disabled": True},
        ],
        "type": "single",
        "orientation": "horizontal",
        "size": "sm",
    }
    assert multiple_group.value == ["Bold"]
    assert multiple_group.props["type"] == "multiple"
    assert overlay.child_keys == ["base", "content"]
    assert overlay["base"] is base
    assert overlay["content"] is action
    assert overlay.props == {
        "showOn": "hover-or-focus",
        "isOpen": False,
        "scrim": "light",
        "position": "bottom",
        "align": "center",
    }


def test_astryx_lightbox_and_toggle_group_reject_invalid_shapes() -> None:
    with pytest.raises(ValueError, match="at least one item"):
        ax.Lightbox([])

    with pytest.raises(ValueError, match="require 'src' and 'alt'"):
        ax.Lightbox({"src": "chart.jpg"})

    with pytest.raises(ValueError, match="must be 'image' or 'video'"):
        ax.Lightbox({"src": "chart.jpg", "alt": "Chart", "type": "audio"})

    with pytest.raises(ValueError, match="selection_mode"):
        ax.ToggleButtonGroup([], label="View", selection_mode="exclusive")

    with pytest.raises(TypeError, match="single-selection value"):
        ax.ToggleButtonGroup([], value=["grid"], label="View")


def test_astryx_theme_applies_reusable_brand_to_child_widgets() -> None:
    brand = ax.Brand(
        "desk",
        **{
            "color-accent": ("#0057b8", "#79b8ff"),
            "--color-text-primary": ("#111827", "#f9fafb"),
            "color-background-card": ("#ffffff", "#111111"),
            "radius-container": "8px",
        },
    )
    button = ax.Button("Run")
    panel = ax.Theme({"button": button}, brand=brand, mode="system", gap=3)

    assert brand == {
        "name": "desk",
        "tokens": {
            "--color-accent": ["#0057b8", "#79b8ff"],
            "--color-text-primary": ["#111827", "#f9fafb"],
            "--color-background-card": ["#ffffff", "#111111"],
            "--radius-container": "8px",
        },
    }
    assert panel.brand == brand
    assert panel.color_mode == "system"
    assert panel.props["gap"] == 3
    assert button.brand == brand
    assert button.color_mode == "system"


def test_astryx_built_theme_applies_precompiled_theme_descriptor_to_child_widgets(
    tmp_path: Path,
) -> None:
    css_path = tmp_path / "desk-theme.css"
    css_path.write_text(
        '[data-astryx-theme="desk-built"] { --color-accent: #0057b8; }',
        encoding="utf-8",
    )
    theme = ax.BuiltTheme(
        "desk-built",
        css=css_path,
        tokens={"color-accent": "#0057b8", "--radius-container": "6px"},
    )
    button = ax.Button("Run")
    panel = ax.Theme({"button": button}, brand=theme, mode="dark")

    assert theme == {
        "name": "desk-built",
        "built": True,
        "tokens": {"--color-accent": "#0057b8", "--radius-container": "6px"},
        "css": '[data-astryx-theme="desk-built"] { --color-accent: #0057b8; }',
        "components": {},
    }
    assert panel.brand == theme
    assert panel.color_mode == "dark"
    assert button.brand == theme
    assert button.color_mode == "dark"


@pytest.mark.parametrize("mode", ["light", "dark", "system"])
def test_astryx_theme_accepts_supported_modes_for_runtime_and_built_themes(
    mode: str,
) -> None:
    runtime = ax.Theme(
        brand=ax.Brand("runtime", **{"color-accent": ("#111111", "#eeeeee")}), mode=mode
    )
    built = ax.Theme(brand=ax.BuiltTheme("neutral"), mode=mode)

    assert runtime.color_mode == mode
    assert built.color_mode == mode
    assert built.brand == {
        "name": "neutral",
        "built": True,
        "tokens": {},
        "css": "",
        "components": {},
    }


def test_astryx_theme_rejects_invalid_theme_modes() -> None:
    with pytest.raises(ValueError, match="is not a valid ColorMode; use one of 'light', 'dark', 'system', 'jupyterlab'"):
        ax.Theme(color_mode="sepia")


def test_astryx_typeahead_can_use_python_backed_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    widget = ax.Typeahead(
        ["AAPL", "MSFT"],
        label="Symbol",
        search=lambda query: [{"id": f"{query}-1", "label": query.upper()}],
    )
    sent: list[dict[str, object]] = []
    monkeypatch.setattr(
        widget, "send", lambda content, buffers=None: sent.append(content)
    )

    widget._handle_frontend_message(
        widget,
        {"type": "search", "request_id": "req-1", "query": "nvda"},
        None,
    )

    assert widget.search_mode == "python"
    assert sent == [
        {
            "type": "search-results",
            "request_id": "req-1",
            "query": "nvda",
            "items": [{"id": "nvda-1", "label": "NVDA"}],
        },
    ]


def test_astryx_tokenizer_static_search_remains_default() -> None:
    widget = ax.Tokenizer(["Bid", "Ask"], value=["Bid"], label="Fields")

    assert widget.search_mode == "static"
    assert widget.props["items"] == [
        {"id": "Bid", "label": "Bid"},
        {"id": "Ask", "label": "Ask"},
    ]


def test_astryx_command_palette_can_use_python_backed_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    widget = ax.CommandPalette(
        [{"id": "refresh", "label": "Refresh"}],
        search=lambda query: [{"id": f"{query}-cmd", "label": f"Run {query}"}],
    )
    sent: list[dict[str, object]] = []
    monkeypatch.setattr(
        widget, "send", lambda content, buffers=None: sent.append(content)
    )

    widget._handle_frontend_message(
        widget,
        {"type": "search", "request_id": "cmd-1", "query": "rebalance"},
        None,
    )

    assert widget.search_mode == "python"
    assert sent == [
        {
            "type": "search-results",
            "request_id": "cmd-1",
            "query": "rebalance",
            "items": [{"id": "rebalance-cmd", "label": "Run rebalance"}],
        },
    ]


def test_astryx_table_normalizes_rows_and_supports_notebook_row_helpers() -> None:
    table = ax.Table(
        rows=[
            {"symbol": "AAPL", "price": 195.12, "venue": "XNAS", "status": "Open"},
            {"symbol": "MSFT", "price": 423.85, "venue": "XNAS", "status": "Open"},
        ],
        columns=[
            {"key": "symbol", "header": "Symbol", "sortable": True, "width": 1},
            {
                "key": "price",
                "header": "Price",
                "align": "end",
                "width": {"kind": "pixel", "value": 96},
            },
            ("Venue", "venue"),
            "status",
        ],
        row_key="symbol",
        selected=["AAPL"],
        selects="multiple",
        sortable=True,
        sort_key="price",
        sort_direction="desc",
        density="compact",
        dividers="grid",
        hover=True,
        width="720px",
    )

    assert table.width == "720px"
    assert table.row_key == "symbol"
    assert table.props["density"] == "compact"
    assert table.selected == ["AAPL"]
    assert table.selects == "multiple"
    assert table.sortable is True
    assert table.sort_key == "price"
    assert table.sort_direction == "desc"
    assert table.columns == [
        {
            "key": "symbol",
            "header": "Symbol",
            "sortable": True,
            "width": {"kind": "proportional", "value": 1},
        },
        {
            "key": "price",
            "header": "Price",
            "align": "end",
            "width": {"kind": "pixel", "value": 96},
        },
        {
            "key": "venue",
            "header": "Venue",
            "width": {"kind": "proportional", "value": 1},
        },
        {
            "key": "status",
            "header": "status",
            "width": {"kind": "proportional", "value": 1},
        },
    ]
    assert table.rows == [
        {"symbol": "AAPL", "price": 195.12, "venue": "XNAS", "status": "Open"},
        {"symbol": "MSFT", "price": 423.85, "venue": "XNAS", "status": "Open"},
    ]

    assert (
        table.append_row(
            {"symbol": "TSLA", "price": 187.42, "venue": "XNAS", "status": "Open"}
        )
        == "TSLA"
    )
    assert (
        table.prepend_row(
            {"symbol": "AMD", "price": 159.55, "venue": "XNAS", "status": "Open"}
        )
        == "AMD"
    )
    table.update_row("MSFT", {"price": 426.11, "status": "Filled"})
    table.remove_row("AAPL")

    assert [row["symbol"] for row in table.rows] == ["AMD", "MSFT", "TSLA"]
    assert table.selected == []
    assert table.rows[1]["price"] == 426.11
    assert table.rows[1]["status"] == "Filled"
    with pytest.raises(ValueError, match="table row already exists: MSFT"):
        table.append_row(
            {"symbol": "MSFT", "price": 1, "venue": "XNAS", "status": "Duplicate"}
        )

    with pytest.raises(KeyError, match="table row not found: AAPL"):
        table.remove_row("AAPL")


def test_astryx_table_selection_and_sort_callbacks() -> None:
    table = ax.Table(
        rows=[
            {"symbol": "AAPL", "price": 195.12},
            {"symbol": "MSFT", "price": 423.85},
        ],
        columns=[
            {"key": "symbol", "header": "Symbol", "sortable": True},
            {"key": "price", "header": "Price", "sortable": True},
        ],
        row_key="symbol",
        selected=["AAPL"],
        selects="multiple",
        sortable=True,
    )
    selected_calls = []
    sort_calls = []

    table.on_select(lambda widget: selected_calls.append(widget.selected))
    table.on_sort(
        lambda widget: sort_calls.append((widget.sort_key, widget.sort_direction))
    )
    table.selected = ["AAPL", "MSFT"]
    table._handle_frontend_message(
        table, {"type": "selection", "selected": table.selected}, None
    )
    table.sort_key = "price"
    table.sort_direction = "asc"
    table._handle_frontend_message(
        table, {"type": "sort", "sort_key": "price", "sort_direction": "asc"}, None
    )

    assert selected_calls == [["AAPL", "MSFT"]]
    assert sort_calls == [("price", "asc")]


def test_astryx_table_accepts_sequence_rows_without_columns() -> None:
    table = ax.Table(rows=[("Budget", "PDF"), ("Onboarding", "XLS")], row_key=None)

    assert table.row_key == "__row_id"
    assert table.columns == [
        {
            "key": "column_1",
            "header": "column_1",
            "width": {"kind": "proportional", "value": 1},
        },
        {
            "key": "column_2",
            "header": "column_2",
            "width": {"kind": "proportional", "value": 1},
        },
    ]
    assert table.rows == [
        {"column_1": "Budget", "column_2": "PDF", "__row_id": "0"},
        {"column_1": "Onboarding", "column_2": "XLS", "__row_id": "1"},
    ]
    assert table.append_row(("Quarterly", "DOC")) == "2"


@pytest.mark.parametrize(
    "values", [{"id": "C", "qty": 7}, {"cells": {"id": "C", "qty": 7}}, ["C", 7]],
)
def test_astryx_table_row_identity_updates_preserve_selection(values) -> None:
    table = ax.Table(
        [{"id": "A", "qty": 1}, {"id": "B", "qty": 2}], row_key="id", selected=["B", "A"],
    )

    table.update_row("A", values)

    assert table.rows == [{"id": "C", "qty": 7}, {"id": "B", "qty": 2}]
    assert table.selected == ["B", "C"]


def test_astryx_table_duplicate_update_is_atomic() -> None:
    rows = [{"id": "A", "qty": 1}, {"id": "B", "qty": 2}]
    table = ax.Table(rows, row_key="id", selected=["A"])

    with pytest.raises(ValueError, match="table row already exists: B"):
        table.update_row("A", {"id": "B", "qty": 7})

    assert table.rows == rows
    assert table.selected == ["A"]


def table_with_messages(rows, **kwargs) -> tuple[ax.Table, list[dict]]:
    table = ax.Table(rows, **kwargs)
    messages: list[dict] = []
    table.send = lambda content, buffers=None: messages.append(content)

    return table, messages


def test_saved_notebook_state_has_the_rows_of_every_cell() -> None:
    cells = [
        ("import anylumino.astryx as ax\n" "table = ax.Table([{'id': 'a', 'v': 0}], ['id', 'v'])\n" "table"),
        "table.update_rows([{'id': 'a', 'v': 1}])\ntable.add_rows([{'id': 'b', 'v': 2}])",
        "import asyncio\nawait asyncio.sleep(0)\ntable.add_rows([{'id': 'c', 'v': 3}])",
    ]
    notebook = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(cell) for cell in cells])

    NotebookClient(notebook, kernel_name="python3").execute()

    states = notebook.metadata.widgets["application/vnd.jupyter.widget-state+json"]["state"].values()
    [state] = [item["state"] for item in states if item["state"].get("component_name") == "Table"]
    assert state["props"]["rows"] == [{"id": "a", "v": 1}, {"id": "b", "v": 2}, {"id": "c", "v": 3}]


def test_astryx_table_replaces_rows_assigned_in_props() -> None:
    table = ax.Table([{"id": "a", "v": 1}])
    assert table.props["rows"] == [{"id": "a", "v": 1}]
    new_rows = [{"id": "b", "v": 2}]

    table.props = {**table.props, "rows": new_rows}

    assert table.rows == [{"id": "b", "v": 2}]
    assert table.get_state("props")["props"]["rows"] == [{"id": "b", "v": 2}]

    table.update_rows([{"id": "b", "v": 3}])

    assert table.props["rows"] == [{"id": "b", "v": 3}]
    assert new_rows == [{"id": "b", "v": 2}]


def test_astryx_table_rows_sent_from_another_thread_match_their_revision(monkeypatch) -> None:
    table = ax.Table([{"id": "a", "v": 0}])
    sent: list[tuple[int, list]] = []

    def record(content: dict, buffers: object = None) -> None:
        if "rows" in content and content["type"] != "table-delta":
            sent.append((content["revision"], [dict(row) for row in content["rows"]]))

    def record_state(data: dict | None = None, **_kwargs: object) -> None:
        props = (data or {}).get("state", {}).get("props", {})
        if "rows" in props:
            sent.append((props["revision"], [dict(row) for row in props["rows"]]))

    table.send = record
    monkeypatch.setattr(table.comm, "send", record_state)
    request = Thread(target=table._handle_frontend_message, args=(table, {"type": "table-snapshot"}, []))
    send_delta = table._send_delta

    def send_delta_during_a_request(*args: object, **kwargs: object) -> None:
        request.start()
        request.join(0.5)
        send_delta(*args, **kwargs)

    table._send_delta = send_delta_during_a_request

    table.update_rows([{"id": "a", "v": 1}])
    request.join(5)

    # The change and the request each send every row once
    assert sent == [(1, [{"id": "a", "v": 1}])] * 2


def test_astryx_table_update_and_add_rows_send_only_those_rows() -> None:
    table, messages = table_with_messages([{"id": "a", "v": 1, "w": 2}, {"id": "b", "v": 3, "w": 4}])

    table.update_rows([{"id": "b", "v": 5}])
    table.add_rows([{"id": "c", "v": 6, "w": 7}, {"id": "d", "v": 8, "w": 9}], top=True)
    table.add_rows([{"id": "e", "v": 10}])

    assert messages == [
        {"type": "table-delta", "revision": 1, "op": "update", "rows": [{"id": "b", "v": 5}]},
        {
            "type": "table-delta",
            "revision": 2,
            "op": "add",
            "top": True,
            "rows": [{"id": "c", "v": 6, "w": 7}, {"id": "d", "v": 8, "w": 9}],
        },
        {"type": "table-delta", "revision": 3, "op": "add", "top": False, "rows": [{"id": "e", "v": 10, "w": ""}]},
    ]
    assert table.rows == [
        {"id": "c", "v": 6, "w": 7},
        {"id": "d", "v": 8, "w": 9},
        {"id": "a", "v": 1, "w": 2},
        {"id": "b", "v": 5, "w": 4},
        {"id": "e", "v": 10, "w": ""},
    ]


def test_astryx_table_row_methods_send_row_changes() -> None:
    table, messages = table_with_messages([{"id": "a", "v": 1}, {"id": "b", "v": 2}], selected=["a"])

    table.append_row({"id": "c", "v": 3})
    table.prepend_row({"id": "d", "v": 4})
    table.update_row("b", {"v": 5})
    table.remove_row("a")

    assert messages == [
        {"type": "table-delta", "revision": 1, "op": "add", "top": False, "rows": [{"id": "c", "v": 3}]},
        {"type": "table-delta", "revision": 2, "op": "add", "top": True, "rows": [{"id": "d", "v": 4}]},
        {"type": "table-delta", "revision": 3, "op": "update", "rows": [{"id": "b", "v": 5}]},
        {"type": "table-delta", "revision": 4, "op": "delete", "ids": ["a"]},
    ]
    assert table.rows == [{"id": "d", "v": 4}, {"id": "b", "v": 5}, {"id": "c", "v": 3}]
    assert table.selected == []


def state_rows(table: ax.Table) -> list[tuple[int, list]]:
    """Record the revision and rows of every state the table sends."""
    states: list[tuple[int, list]] = []

    def record(data: dict | None = None, **_kwargs: object) -> None:
        props = (data or {}).get("state", {}).get("props")
        if props is not None:
            states.append((props["revision"], [dict(row) for row in props["rows"]]))

    table.comm.send = record

    return states


def test_astryx_table_replacements_and_view_requests_send_every_row() -> None:
    table, messages = table_with_messages([{"id": "a", "v": 1}, {"id": "b", "v": 2}])
    states = state_rows(table)

    table._handle_frontend_message(table, {"type": "table-snapshot"}, [])
    table.set_rows([{"id": "c", "v": 3}])
    table.set_rows([{"id": "c", "v": 3}])
    table.update_row("c", {"id": "d"})

    assert messages == []
    assert states == [
        (0, [{"id": "a", "v": 1}, {"id": "b", "v": 2}]),
        (1, [{"id": "c", "v": 3}]),
        (2, [{"id": "d", "v": 3}]),
    ]


def test_astryx_table_sends_rows_changed_outside_a_cell_once_after_a_delay(monkeypatch) -> None:
    monkeypatch.setattr(data, "TABLE_STATE_DELAY", 0)

    async def change_rows() -> None:
        table, messages = table_with_messages([{"id": "a", "v": 0}])
        states = state_rows(table)

        table.update_rows([{"id": "a", "v": 1}])
        table.update_rows([{"id": "a", "v": 2}])

        assert states == []
        async with asyncio.timeout(5):
            while not states:
                await asyncio.sleep(0.01)

        assert states == [(2, [{"id": "a", "v": 2}])]
        assert [content["type"] for content in messages] == ["table-delta", "table-delta"]

    asyncio.run(change_rows())


class SteppedLoop:
    """An event loop whose timers run only when the test runs them."""

    def __init__(self) -> None:
        self.timers: list = []

    def is_running(self) -> bool:
        return True

    def is_closed(self) -> bool:
        return False

    def call_soon_threadsafe(self, callback, *args) -> None:
        callback(*args)

    def call_later(self, _delay, callback, *args) -> None:
        self.timers.append(lambda: callback(*args))


def test_astryx_table_keeps_one_state_timer_when_cells_end_during_updates(monkeypatch) -> None:
    monkeypatch.setattr(data, "_state_timer", None)  # restored, so no later test waits for this loop
    table, _messages = table_with_messages([{"id": "a", "v": 0}])
    states = state_rows(table)
    table._loop = loop = SteppedLoop()

    for value in range(1, 4):
        table.update_rows([{"id": "a", "v": value}])
        data._send_stale_tables()  # a cell ends while the timer is pending

    table.update_rows([{"id": "a", "v": 4}])
    assert len(loop.timers) == 1

    loop.timers.pop()()

    assert states == [(value, [{"id": "a", "v": value}]) for value in range(1, 5)]

    table.update_rows([{"id": "a", "v": 5}])
    assert len(loop.timers) == 1


@pytest.mark.parametrize("changed_in_the_loop", [True, False], ids=["stops-before-the-timer", "stopped"])
def test_astryx_table_of_a_stopped_loop_does_not_hold_back_other_tables(monkeypatch, changed_in_the_loop) -> None:
    monkeypatch.setattr(data, "TABLE_STATE_DELAY", 0.05)
    stopped_loop = asyncio.new_event_loop()

    async def make_table() -> tuple[ax.Table, list]:
        table, _messages = table_with_messages([{"id": "a", "v": 0}])
        states = state_rows(table)
        if changed_in_the_loop:
            table.update_rows([{"id": "a", "v": 1}])

        return table, states

    async def change_other_table() -> None:
        table, _messages = table_with_messages([{"id": "b", "v": 0}])
        states = state_rows(table)

        table.update_rows([{"id": "b", "v": 2}])

        async with asyncio.timeout(5):
            while not states:
                await asyncio.sleep(0.01)

        assert states == [(1, [{"id": "b", "v": 2}])]

    try:
        stopped, stopped_states = stopped_loop.run_until_complete(make_table())
        if not changed_in_the_loop:
            stopped.update_rows([{"id": "a", "v": 1}])

        asyncio.run(change_other_table())

        assert stopped_states == [(1, [{"id": "a", "v": 1}])]
    finally:
        stopped_loop.close()


@pytest.mark.parametrize(
    ("method", "rows", "error", "message"),
    [
        ("update_rows", [{"id": "a", "v": 9}, {"id": "z", "v": 9}], KeyError, "table row not found: z"),
        ("update_rows", [{"v": 9}], ValueError, "row lacks the row key 'id'"),
        ("add_rows", [{"id": "c"}, {"id": "a"}], ValueError, "table row already exists: a"),
        ("add_rows", [{"id": "c"}, {"id": "c"}], ValueError, "table row already exists: c"),
    ],
)
def test_astryx_table_rejected_row_changes_change_nothing(method, rows, error, message) -> None:
    table, messages = table_with_messages([{"id": "a", "v": 1}])

    with pytest.raises(error, match=message):
        getattr(table, method)(rows)

    assert table.rows == [{"id": "a", "v": 1}]
    assert messages == []


def test_astryx_table_added_rows_without_ids_get_unused_ones() -> None:
    table, messages = table_with_messages([{"v": 1}, {"v": 2}])

    table.add_rows([{"v": 3}, {"id": 4, "v": 4}, {"v": 5}], top=True)
    table.add_rows([])
    table.update_rows([])

    assert table.rows == [{"v": 3, "id": 2}, {"id": 4, "v": 4}, {"v": 5, "id": 3}, {"v": 1, "id": 0}, {"v": 2, "id": 1}]
    assert [content["revision"] for content in messages] == [1]


@pytest.mark.parametrize("ids", [("A", "A"), (1, "1")])
def test_astryx_table_rejects_duplicate_row_ids(ids) -> None:
    with pytest.raises(ValueError, match=f"table row already exists: {ids[1]}"):
        ax.Table([{"id": value} for value in ids], row_key="id")


def test_astryx_table_duplicate_replacement_is_atomic() -> None:
    rows = [{"id": "A", "qty": 1}, {"id": "B", "qty": 2}]
    table = ax.Table(rows, row_key="id", selected=["A"])

    with pytest.raises(ValueError, match="table row already exists: C"):
        table.set_rows([{"name": "C"}, {"name": "C"}], columns=["name"], row_key="name")

    assert table.rows == rows
    assert table.row_key == "id"
    assert table.selected == ["A"]


def test_astryx_widget_children_are_keyed_and_composable() -> None:
    button = ax.Button("Run")
    symbol = ax.TextInput(value="AAPL", label="Symbol")
    stack = ax.Stack(
        {"button": button, "symbol": symbol}, direction="horizontal", gap=2
    )

    assert stack.component_name == "Stack"
    assert stack.child_keys == ["button", "symbol"]
    assert stack["button"] is button
    assert stack.get_owner("symbol") is symbol
    assert stack.props == {"direction": "horizontal", "gap": 2}
    assert stack.get_state(key=["widgets"])["widgets"] == [
        f"anywidget:{button.model_id}",
        f"anywidget:{symbol.model_id}",
    ]


def test_single_widget_child_is_wrapped_instead_of_iterated() -> None:
    symbol = ax.TextInput(value="NVDA", label="Symbol")
    field = ax.Field(symbol, label="Wrapped symbol")
    quantity = ax.NumberInput(value=100, label="Quantity")
    group = ax.InputGroup(quantity, label="Quantity", suffix="sh")
    card = ax.Card({"body": ax.Text("Body")})
    theme = ax.Theme(card, brand=ax.Brand("desk", **{"color-accent": "#0057b8"}))

    assert field.child_keys == ["widget-1"]
    assert field.get_widget(0) is symbol
    assert group.child_keys == ["widget-1"]
    assert group.get_widget(0) is quantity
    assert theme.child_keys == ["widget-1"]
    assert theme.get_widget(0) is card
    assert card.brand == theme.brand


def test_keyed_children_widgets_reject_iteration() -> None:
    field = ax.Field(ax.TextInput(value="NVDA"), label="Wrapped symbol")
    panel = TabPanel({"first": TextWidget("First")})

    with pytest.raises(TypeError, match="Field is not iterable"):
        list(field)

    with pytest.raises(TypeError, match="TabPanel is not iterable"):
        list(panel)


def test_keyed_access_matches_across_layouts_and_components() -> None:
    first = TextWidget("First")
    second = TextWidget("Second")
    panel = TabPanel({"first": first, " second ": second})
    stack = ax.Stack({"first": ax.Text("First"), " second ": ax.Text("Second")})

    for keyed in (panel, stack):
        assert keyed.child_keys == ["first", "second"]
        assert 0 in keyed
        assert -2 in keyed
        assert 2 not in keyed
        assert "second" in keyed
        assert " second " in keyed
        assert "missing" not in keyed
        assert keyed[0] is keyed["first"]
        assert keyed.get_key(-1) == "second"
        assert keyed.get_index("second") == 1
        with pytest.raises(KeyError, match="unknown widget key 'missing'"):
            keyed["missing"]

        with pytest.raises(IndexError, match="widget index out of range: 5"):
            keyed[5]


def test_remove_widget_drops_per_child_metadata() -> None:
    split = SplitPanel(
        [TextWidget("One"), TextWidget("Two"), TextWidget("Three")],
        sizes=[1.0, 2.0, 3.0],
    )
    box = HBox([TextWidget("One"), TextWidget("Two")], stretches=[1, 5])
    grid = GridPanel(
        [TextWidget("One"), TextWidget("Two")],
        areas=[{"column": "1"}, {"column": "2"}],
    )

    split.remove_widget(1)
    box.remove_widget(0)
    grid.remove_widget(0)

    assert split.sizes == [1.0, 3.0]
    assert split.child_keys == ["widget-1", "widget-3"]
    assert box.stretches == [5]
    assert grid.areas == [{"column": "2"}]


def _box_with_stretches(a, b):
    return BoxPanel({"a": a, "b": b}, stretches=[1, 3]), "stretches", [1, 3], 0


def _split_with_sizes(a, b):
    return SplitPanel({"a": a, "b": b}, sizes=[1.0, 3.0]), "sizes", [1.0, 3.0], 2.0


def _grid_with_areas(a, b):
    return GridPanel({"a": a, "b": b}, areas=[{"column": "1 / 3"}, {}]), "areas", [{"column": "1 / 3"}, {}], {}


def _astryx_split_with_sizes(a, b):
    return ax.SplitPanel({"a": a, "b": b}, sizes=[1.0, 3.0]), "sizes", [1.0, 3.0], 2.0


PANELS_WITH_CHILD_SETTINGS = [_box_with_stretches, _split_with_sizes, _grid_with_areas, _astryx_split_with_sizes]


def _move_a_to_end(panel, _a, _b):
    panel.move_widget("a", 1)


def _assign_reversed(panel, a, b):
    panel.widgets = [b, a]


def _drag_a_to_end(panel, _a, _b):
    panel._handle_frontend_message(panel, {"type": "move", "from": 0, "to": 1}, None)


@pytest.mark.parametrize("make_panel", PANELS_WITH_CHILD_SETTINGS)
@pytest.mark.parametrize("reorder", [_move_a_to_end, _assign_reversed, _drag_a_to_end])
def test_child_settings_follow_their_child_when_reordered(make_panel, reorder) -> None:
    if reorder is _drag_a_to_end and make_panel is _astryx_split_with_sizes:
        pytest.skip("Astryx panels have no drag-to-reorder message")

    a, b = ax.Text("A"), ax.Text("B")
    panel, name, (first, second), _new_entry = make_panel(a, b)

    reorder(panel, a, b)

    assert panel.child_keys == ["b", "a"]
    assert getattr(panel, name) == [second, first]


@pytest.mark.parametrize("make_panel", PANELS_WITH_CHILD_SETTINGS)
def test_child_settings_drop_a_child_removed_by_assignment(make_panel) -> None:
    a, b = ax.Text("A"), ax.Text("B")
    panel, name, (_first, second), _new_entry = make_panel(a, b)

    panel.widgets = [b]

    assert panel.child_keys == ["b"]
    assert getattr(panel, name) == [second]


@pytest.mark.parametrize("make_panel", PANELS_WITH_CHILD_SETTINGS)
@pytest.mark.parametrize("add", ["add_widget", "assign"])
def test_added_child_gets_a_new_child_setting(make_panel, add) -> None:
    a, b, c = ax.Text("A"), ax.Text("B"), ax.Text("C")
    panel, name, (first, second), new_entry = make_panel(a, b)

    if add == "add_widget":
        panel.add_widget(c, key="c")
    else:
        panel.widgets = [a, b, c]

    assert len(panel.child_keys) == 3
    assert getattr(panel, name) == [first, second, new_entry]


@pytest.mark.parametrize("panel_class", [BoxPanel, SplitPanel, GridPanel, ax.SplitPanel])
def test_empty_child_settings_stay_empty(panel_class) -> None:
    a, b, c = ax.Text("A"), ax.Text("B"), ax.Text("C")
    panel = panel_class({"a": a, "b": b})
    name = next(iter(panel._child_settings))

    panel.add_widget(c, key="c")
    panel.move_widget("a", 2)
    panel.remove_widget("b")

    assert panel.child_keys == ["c", "a"]
    assert getattr(panel, name) == []


def test_reordering_keeps_titles_owners_and_selection_with_their_child() -> None:
    a, b, c = ax.Text("A"), ax.Text("B"), ax.Text("C")
    tabs = TabPanel({"a": a, "b": b, "c": c}, titles={"a": "Alpha", "b": "Beta", "c": "Gamma"})
    tabs.select_key("b")

    tabs.widgets = [c, b, a]

    assert tabs.child_keys == ["c", "b", "a"]
    assert tabs.titles == ["Gamma", "Beta", "Alpha"]
    assert tabs.selected_key == "b"
    assert [tabs.get_owner(key) for key in ("a", "b", "c")] == [a, b, c]


def test_remove_widget_can_close_the_removed_child() -> None:
    kept = TextWidget("Kept")
    closed = TextWidget("Closed")
    panel = TabPanel({"kept": kept, "closed": closed})

    assert panel.remove_widget("closed", close=True) is closed
    assert closed.comm is None
    assert kept.comm is not None


def test_assigning_widgets_rekeys_and_readopts_children() -> None:
    first = TextWidget("First")
    second = TextWidget("Second")
    panel = TabPanel({"first": first, "second": second})

    added = TextWidget("Added")
    panel.widgets = [second, added]

    assert panel.child_keys == ["second", "widget-3"]
    assert panel.titles == ["second", ""]
    assert panel["second"] is second
    assert panel["widget-3"] is added


def test_assigning_astryx_widgets_propagates_the_brand() -> None:
    brand = ax.Brand("desk", **{"color-accent": "#0057b8"})
    theme = ax.Theme({"first": ax.Text("First")}, brand=brand, mode="dark")
    added = ax.Text("Added")

    theme.widgets = [*theme.widgets, added]

    assert theme.child_keys == ["first", "widget-2"]
    assert added.brand == brand
    assert added.color_mode == "dark"


def test_move_widget_keeps_keys_titles_and_selection_aligned() -> None:
    panel = TabPanel(
        {"alpha": TextWidget("A"), "beta": TextWidget("B"), "gamma": TextWidget("C")},
        selected_index=2,
    )
    gamma = panel["gamma"]

    panel._handle_frontend_message(panel, {"type": "move", "from": 0, "to": 2}, None)

    assert panel.child_keys == ["beta", "gamma", "alpha"]
    assert panel.titles == ["beta", "gamma", "alpha"]
    assert panel.selected_index == 1
    assert panel.selected_key == "gamma"
    assert panel["gamma"] is gamma


def test_activation_callbacks_share_one_registration_idiom() -> None:
    clicks: list[object] = []
    actions: list[object] = []
    toolbar = Toolbar([{"id": "reset", "label": "Reset"}])
    menu = ax.DropdownMenu([{"label": "Export", "value": "export"}], label="Actions")
    picker = DatePicker("2026-07-09")
    button = ax.Button("Run")
    checkbox = ax.Checkbox(False, label="Enabled")

    for widget in (toolbar, menu, picker, button, checkbox):
        widget.on_click(lambda source: clicks.append(source))
        widget.on_action(lambda source, value: actions.append((source, value)))

    toolbar._handle_frontend_event(toolbar, {"type": "activate", "id": "reset"}, None)
    menu._handle_frontend_message(menu, {"type": "click", "value": "export"}, None)
    picker.value = "2026-07-10"
    button._handle_frontend_message(button, {"type": "click"}, None)
    checkbox.value = True

    assert clicks == [toolbar, menu, picker, button, checkbox]
    assert actions == [
        (toolbar, "reset"),
        (menu, "export"),
        (picker, "2026-07-10"),
        (checkbox, True),
    ]


@pytest.mark.parametrize(
    ("widget", "next_value"),
    [
        (ax.Checkbox(False, label="Enabled"), True),
        (ax.Switch(False, label="Live"), True),
        (ax.TextInput(value="AAPL", label="Symbol"), "MSFT"),
        (ax.NumberInput(10, label="Qty"), 25),
    ],
)
def test_astryx_value_widgets_run_constructor_callbacks_on_value_change(
    widget: ax.Widget, next_value: object
) -> None:
    clicks: list[object] = []
    actions: list[tuple[object, object]] = []
    widget.on_click(lambda source: clicks.append(source))
    widget.on_action(lambda source, value: actions.append((source, value)))

    assert clicks == []
    widget.value = next_value

    assert clicks == [widget]
    assert actions == [(widget, next_value)]


def test_activation_callbacks_can_be_unregistered() -> None:
    calls: list[str] = []

    def on_click(_widget: object) -> None:
        calls.append("click")

    def on_action(_widget: object, _value: object) -> None:
        calls.append("action")

    picker = DatePicker("2026-07-09", callbacks=[on_click])
    picker.on_action(on_action)
    picker.value = "2026-07-10"
    picker.on_click(on_click, remove=True)
    picker.on_action(on_action, remove=True)
    picker.value = "2026-07-11"

    assert calls == ["action", "click"]


def test_toolbar_callback_map_stays_mutable() -> None:
    calls: list[str] = []
    toolbar = Toolbar([{"id": "reset", "label": "Reset"}])

    toolbar.callbacks["reset"] = lambda action_id: calls.append(action_id)
    toolbar._handle_frontend_event(toolbar, {"type": "activate", "id": "reset"}, None)
    del toolbar.callbacks["reset"]
    toolbar._handle_frontend_event(toolbar, {"type": "activate", "id": "reset"}, None)

    assert calls == ["reset"]


def test_astryx_grid_columns_accept_ints_mappings_and_repeat_strings() -> None:
    fixed = ax.Grid(columns=3)
    mapped = ax.Grid(columns={"minWidth": 280, "repeat": "fit", "max": 4})
    translated = ax.Grid(columns="repeat(auto-fit, minmax(260px, 1fr))")
    filled = ax.Grid(columns="repeat(auto-fill, minmax(300px, 1fr))")

    assert fixed.props["columns"] == 3
    assert mapped.props["columns"] == {"minWidth": 280, "repeat": "fit", "max": 4}
    assert translated.props["columns"] == {"minWidth": 260, "repeat": "fit"}
    assert filled.props["columns"] == {"minWidth": 300, "repeat": "fill"}


def test_astryx_grid_rejects_css_columns_astryx_cannot_render() -> None:
    with pytest.raises(TypeError, match="'1fr 1fr' is not supported"):
        ax.Grid(columns="1fr 1fr")

    with pytest.raises(TypeError, match="must be an int, a mapping, or a repeat"):
        ax.Grid(columns=2.5)


def test_astryx_color_mode_supports_the_jupyterlab_theme() -> None:
    button = ax.Button("Run")
    theme = ax.Theme({"button": button}, mode="jupyterlab")

    assert theme.color_mode == "jupyterlab"
    assert button.color_mode == "jupyterlab"


def test_astryx_continuous_update_defers_input_values() -> None:
    live = ax.TextInput(value="AAPL", label="Symbol")
    deferred = ax.TextInput(value="AAPL", label="Symbol", continuous_update=False)
    slider = ax.Slider(value=42, label="Risk", continuous_update=False)

    assert live.continuous_update is True
    assert deferred.continuous_update is False
    assert slider.continuous_update is False
    assert "continuous_update" not in deferred.props


def test_every_frontend_message_type_has_a_python_handler() -> None:
    """Guard the cross-language message contract.

    A frontend ``model.send`` with no matching Python branch is traffic nobody
    reads, sent once per keystroke for input components. Adding a message type
    means wiring a handler and naming it here.
    """
    handled = {
        "activate",  # _ActionWidget._handle_frontend_event
        "anylumino-bundle",  # SharedBundleWidget._send_bundle
        "click",  # ComponentWidget
        "close",  # ComponentWidget._handle_frontend_message, TabPanel._handle_frontend_message
        "move",  # LayoutWidget._handle_frontend_message
        "open",  # ComponentWidget._handle_frontend_message
        "search",  # astryx Widget._handle_frontend_message
        "selection",  # astryx Table
        "sort",  # astryx Table
        "stop",  # astryx Chat
        "submit",  # astryx Chat
    }
    static_dir = Path(static_asset("astryx/astryx_widget.js")).parent.parent
    sources = [path for path in static_dir.rglob("*") if path.suffix in {".js", ".mjs"}]
    assert sources, "no frontend sources found"

    sent = set()
    for path in sources:
        text = path.read_text(encoding="utf-8")
        sent.update(re.findall(r"""\.send\(\{\s*type:\s*["'](\w[\w-]*)["']""", text))
        sent.update(re.findall(r"""message\.type\s*=\s*["'](\w[\w-]*)["']""", text))

    assert sent, "no frontend message types found"
    assert sent <= handled, f"unhandled frontend message types: {sorted(sent - handled)}"


def test_astryx_chat_syncs_messages_and_turn_state() -> None:
    messages = [
        {"role": "user", "content": "Add a slider", "status": "sent"},
        {
            "role": "assistant",
            "content": "Reading **sales.csv**",
            "tool_calls": [{"name": "Read", "target": "sales.csv", "status": "running"}],
        },
        {"role": "system", "content": "Session resumed"},
    ]

    chat = ax.Chat(messages, is_streaming=True, placeholder="Ask", disabled=True, width=360)

    assert "Chat" in ax.__all__
    assert chat.get_state(
        key=[
            "component_name",
            "messages",
            "is_streaming",
            "placeholder",
            "disabled",
            "width",
            "height",
            "props",
        ]
    ) == {
        "component_name": "Chat",
        "messages": messages,
        "is_streaming": True,
        "placeholder": "Ask",
        "disabled": True,
        "width": "360px",
        "height": "480px",
        "props": {},
    }


def test_astryx_chat_submit_and_stop_reach_registered_callbacks() -> None:
    chat = ax.Chat()
    submitted: list[tuple[object, str]] = []
    other: list[str] = []
    stopped: list[object] = []

    def record_other(_chat: object, text: str) -> None:
        other.append(text)

    chat.on_submit(lambda widget, text: submitted.append((widget, text)))
    chat.on_submit(record_other)
    chat.on_stop(stopped.append)
    chat._handle_frontend_message(chat, {"type": "submit", "value": "Add a slider"}, None)
    chat.on_submit(record_other, remove=True)
    chat._handle_frontend_message(chat, {"type": "submit", "value": "Make it red"}, None)
    chat._handle_frontend_message(chat, {"type": "stop"}, None)

    assert submitted == [(chat, "Add a slider"), (chat, "Make it red")]
    assert other == ["Add a slider"]
    assert stopped == [chat]


def test_astryx_disabled_chat_ignores_submit_but_not_stop() -> None:
    chat = ax.Chat(disabled=True)
    submitted: list[str] = []
    stopped: list[object] = []
    chat.on_submit(lambda _chat, text: submitted.append(text))
    chat.on_stop(stopped.append)

    chat._handle_frontend_message(chat, {"type": "submit", "value": "Add a slider"}, None)
    chat._handle_frontend_message(chat, {"type": "stop"}, None)

    assert submitted == []
    assert stopped == [chat]


def test_astryx_log_slider_drives_the_slider_in_exponent_space() -> None:
    slider = ax.LogSlider(100, label="Learning rate", base=10, min_exponent=-4, max_exponent=2)

    assert slider.component_name == "LogSlider"
    assert slider.value == 100
    assert slider.props == {
        "base": 10,
        "minExponent": -4,
        "maxExponent": 2,
        "step": 0.1,
    }


def test_astryx_selection_slider_normalizes_every_option_shape() -> None:
    scalars = ax.SelectionSlider(["XS", "S", "M"], label="Size", marks=True)
    pairs = ax.SelectionSlider([("Small", "s"), ("Large", "l")], label="Size")
    mapping = ax.SelectionSlider({"Low": 1, "High": 9}, label="Level")
    chosen = ax.SelectionSlider(["s", "m", "l"], value="m", label="Size")
    ranged = ax.SelectionSlider(["s", "m", "l"], value=["s", "l"], label="Range")

    assert scalars.component_name == "SelectionSlider"
    assert scalars.value == "XS"
    assert scalars.props["options"] == ["XS", "S", "M"]
    assert scalars.props["marks"] is True
    assert pairs.value == "s"
    assert pairs.props["options"] == [
        {"label": "Small", "value": "s"},
        {"label": "Large", "value": "l"},
    ]
    assert mapping.value == "1"
    assert chosen.value == "m"
    assert ranged.value == ["s", "l"]
    assert "marks" not in chosen.props


def test_astryx_option_sliders_accept_shared_widget_arguments() -> None:
    log = ax.LogSlider(10, label="Rate", continuous_update=False, width="240px")
    selection = ax.SelectionSlider(["a", "b"], label="Pick", disabled=True)

    assert log.continuous_update is False
    assert log.width == "240px"
    assert "continuous_update" not in log.props
    assert selection.disabled is True
    assert selection.continuous_update is True


@pytest.mark.parametrize(
    "widget_type, args, value",
    [(ax.Slider, (37,), 37), (ax.LogSlider, (100,), 100), (ax.SelectionSlider, (["small", "large"],), "small")],
)
@pytest.mark.parametrize("position", ["top", "left"])
def test_astryx_slider_label_positions(widget_type, args, value, position) -> None:
    default = widget_type(*args, label="Size", continuous_update=False)
    widget = widget_type(*args, label="Size", label_position=position, continuous_update=False)

    assert widget.value == value
    assert widget.label == "Size"
    assert widget.continuous_update is False
    assert "labelPosition" not in default.props
    assert widget.props == {**default.props, **({"labelPosition": "left"} if position == "left" else {})}


@pytest.mark.parametrize("widget_type, args", [(ax.Slider, ()), (ax.LogSlider, ()), (ax.SelectionSlider, (["small"],))])
def test_astryx_sliders_reject_invalid_label_positions(widget_type, args) -> None:
    with pytest.raises(ValueError, match="label_position='diagonal' is not a valid LabelPosition"):
        widget_type(*args, label_position="diagonal")


@pytest.mark.parametrize("widget_type, args", [(ax.Slider, ()), (ax.LogSlider, ()), (ax.SelectionSlider, (["small"],))])
@pytest.mark.parametrize("width, expected", [(80, "80px"), ("6rem", "6rem")])
def test_astryx_slider_label_widths(widget_type, args, width, expected) -> None:
    widget = widget_type(*args, label="Size", label_position="left", label_width=width)

    assert widget.props["labelPosition"] == "left"
    assert widget.props["labelWidth"] == expected
    assert widget.label == "Size"


@pytest.mark.parametrize(
    "widget_type, args, value",
    [(ax.TextInput, (), "Trade A"), (ax.Selector, (["Call", "Put"],), "Put"),
     (ax.MultiSelector, (["A", "B"],), ["B"])],
)
@pytest.mark.parametrize("position", ["top", "left"])
def test_astryx_input_label_layout_preserves_values(widget_type, args, value, position) -> None:
    widget = widget_type(*args, value=value, label="Trade", label_position=position, label_width=80)

    assert widget.value == value
    assert widget.label == "Trade"
    assert widget.props["labelWidth"] == "80px"
    assert widget.props.get("labelPosition", "top") == position


@pytest.mark.parametrize("widget_type, args", [(ax.TextInput, ()), (ax.Selector, ([],)), (ax.MultiSelector, ([],))])
def test_astryx_inputs_reject_invalid_label_positions(widget_type, args) -> None:
    with pytest.raises(ValueError, match="label_position='diagonal' is not a valid LabelPosition"):
        widget_type(*args, label_position="diagonal")


def test_astryx_pagination_syncs_the_page_and_reports_page_size_as_an_action() -> None:
    pages = ax.Pagination(3, total_items=120, page_size=20, page_size_options=[10, 20, 50])
    sizes: list[object] = []
    pages.on_action(lambda _widget, value: sizes.append(value))

    pages._handle_frontend_message(pages, {"type": "click", "value": 50}, None)

    assert pages.component_name == "Pagination"
    assert pages.value == 3
    assert pages.props == {
        "totalItems": 120,
        "pageSize": 20,
        "pageSizeOptions": [10, 20, 50],
    }
    assert sizes == [50]


def test_astryx_carousel_composes_children() -> None:
    carousel = ax.Carousel({"first": ax.Text("A"), "second": ax.Text("B")}, buttons=True, snap=True)

    assert carousel.component_name == "Carousel"
    assert carousel.child_keys == ["first", "second"]
    assert carousel.props == {"gap": 1, "hasButtons": True, "hasSnap": True}


def test_astryx_context_menu_dispatches_items_like_a_dropdown() -> None:
    chosen: list[object] = []
    target = ax.Text("Right-click me")
    menu = ax.ContextMenu(
        [("Copy", "copy"), ("Delete", "delete")],
        target,
        action_callbacks=[lambda _widget, value: chosen.append(value)],
    )

    menu._handle_frontend_message(menu, {"type": "click", "value": "delete"}, None)

    assert menu.component_name == "ContextMenu"
    assert menu.get_widget(0) is target
    assert menu.props["items"] == [
        {"label": "Copy", "value": "copy"},
        {"label": "Delete", "value": "delete"},
    ]
    assert menu.last_action == "delete"
    assert chosen == ["delete"]


def test_astryx_power_search_syncs_filters_as_the_value() -> None:
    config = {
        "name": "orders",
        "fields": [{"key": "symbol", "label": "Symbol", "operators": [{"key": "is", "label": "is", "value": {"type": "string"}}]}],
    }
    search = ax.PowerSearch(
        config,
        filters=[{"field": "symbol", "operator": "is", "value": {"type": "string", "value": "AAPL"}}],
        label="Filter",
        clear=True,
    )

    assert search.component_name == "PowerSearch"
    assert search.value == [{"field": "symbol", "operator": "is", "value": {"type": "string", "value": "AAPL"}}]
    assert search.props["config"] == config
    assert search.props["hasClear"] is True
    assert search.label == "Filter"


def test_record_components_take_items_and_expose_the_items_accessor() -> None:
    selector = ax.Selector(["call", "put"], value="call", label="Select")
    assert selector.props["options"] == ["call", "put"]
    assert selector.items == ["call", "put"]

    checkbox_list = ax.CheckboxList(["a", "b"], value=["a"], label="Streams")
    assert checkbox_list.props["items"] == ["a", "b"]
    assert checkbox_list.items == ["a", "b"]

    multi = ax.MultiSelector(["x", "y"], value=["x"], label="Fields")
    assert multi.props["options"] == ["x", "y"]

    slider = ax.SelectionSlider(["s", "m", "l"], value="m", label="Size")
    assert slider.props["options"] == ["s", "m", "l"]

    selector.items = {"Call option": "call2", "Put option": "put2"}
    assert selector.props["options"] == [
        {"label": "Call option", "value": "call2"},
        {"label": "Put option", "value": "put2"},
    ]
    checkbox_list.items = ["a", "b", "c"]
    assert checkbox_list.props["items"] == ["a", "b", "c"]
    assert "options" not in checkbox_list.props


def test_inputs_map_select_on_focus_to_the_frontend_prop() -> None:
    plain_text = ax.TextInput(value="AAPL", label="Symbol")
    assert "selectOnFocus" not in plain_text.props

    selecting_text = ax.TextInput(value="AAPL", label="Symbol", select_on_focus=True)
    assert selecting_text.props["selectOnFocus"] is True

    default_number = ax.NumberInput(10, label="Qty")
    assert "selectOnFocus" not in default_number.props

    opted_out = ax.NumberInput(10, label="Qty", select_on_focus=False)
    assert opted_out.props["selectOnFocus"] is False


def test_astryx_layout_panels_live_in_the_layout_module() -> None:
    assert ax.TabPanel.__module__ == "anylumino.astryx.layout"
    assert ax.SplitPanel.__module__ == "anylumino.astryx.layout"
    assert [panel.component_name for panel in (
        ax.TabPanel(),
        ax.StackedPanel(),
        ax.AccordionPanel(),
        ax.ScrollBox(),
        ax.SplitPanel(),
        ax.ResponsivePanel(),
    )] == ["TabPanel", "StackedPanel", "AccordionPanel", "ScrollBox", "SplitPanel", "ResponsivePanel"]


def test_astryx_tab_panel_keys_titles_and_selection_match_the_lumino_api() -> None:
    orders = ax.Text("Orders")
    fills = ax.Text("Fills")
    logs = ax.Text("Logs")
    tabs = ax.TabPanel({"orders": orders, "fills": fills}, titles={"fills": "Fills today"}, size="sm", divider=False)

    assert tabs.child_keys == ["orders", "fills"]
    assert tabs.titles == ["orders", "Fills today"]
    assert tabs.props == {"size": "sm", "hasDivider": False, "gap": 2}
    assert tabs.selected_index == 0
    assert tabs.selected_key == "orders"

    tabs.select_key("fills")
    assert tabs.selected_index == 1
    assert tabs.selected_widget is fills

    tabs.add_tab(logs, "Log lines", key="logs", select=True)
    assert tabs.child_keys == ["orders", "fills", "logs"]
    assert tabs.titles == ["orders", "Fills today", "Log lines"]
    assert tabs.selected_key == "logs"

    tabs.remove_widget("fills")
    assert tabs.child_keys == ["orders", "logs"]
    assert tabs.selected_key == "logs"


def test_astryx_stacked_panel_selection_can_change() -> None:
    stacked = ax.StackedPanel([ax.Text("A"), ax.Text("B")], keys=["a", "b"], selected_index=1)

    assert stacked.selected_key == "b"
    stacked.select(0)
    assert stacked.selected_key == "a"
    stacked.select_key("b")
    assert stacked.selected_index == 1


def test_astryx_accordion_panel_tracks_open_sections_in_value() -> None:
    single = ax.AccordionPanel({"first": ax.Text("1"), "second": ax.Text("2")})
    assert single.props == {"type": "single", "hasDividers": True}
    assert single.value == "first"
    assert single.open_keys == ["first"]

    single.open_key("second")
    assert single.value == "second"
    single.close_key("second")
    assert single.value == ""
    assert single.open_keys == []

    multiple = ax.AccordionPanel(
        {"first": ax.Text("1"), "second": ax.Text("2"), "third": ax.Text("3")},
        open=["third", 0],
        multiple=True,
        dividers=False,
    )
    assert multiple.props == {"type": "multiple", "hasDividers": False}
    assert multiple.value == ["third", "first"]

    multiple.open_key("second")
    assert multiple.value == ["third", "first", "second"]
    multiple.close_key(0)
    assert multiple.value == ["third", "second"]

    with pytest.raises(ValueError, match="single section"):
        ax.AccordionPanel({"first": ax.Text("1"), "second": ax.Text("2")}, open=["first", "second"])


def test_astryx_scroll_box_forwards_viewport_options() -> None:
    scroll = ax.ScrollBox([ax.Text("Line")], axis="both", label="Log lines", height=240, max_width=600, padding=2)

    assert scroll.label == "Log lines"
    assert scroll.height == "240px"
    assert scroll.props == {"axis": "both", "gap": 2, "padding": 2, "height": 240, "maxWidth": 600}
    with pytest.raises(ValueError, match="axis='diagonal' is not a valid ScrollAxis"):
        ax.ScrollBox([ax.Text("Line")], axis="diagonal")


def test_astryx_split_panel_tracks_orientation_and_sizes() -> None:
    left = ax.Text("Left")
    right = ax.Text("Right")
    split = ax.SplitPanel({"left": left, "right": right}, orientation="vertical", sizes=[0.3, 0.7], min_size=120)

    assert split.props == {"orientation": "vertical", "minSize": 120}
    assert split.sizes == [0.3, 0.7]
    assert split.width == "100%"
    assert split.height == "420px"

    split.remove_widget("left")
    assert split.sizes == [0.7]
    assert split.child_keys == ["right"]
    with pytest.raises(ValueError, match="orientation='diagonal' is not a valid Orientation"):
        ax.SplitPanel([left], orientation="diagonal")


def test_astryx_responsive_panel_forwards_breakpoint_and_directions() -> None:
    panel = ax.ResponsivePanel([ax.Text("A"), ax.Text("B")], breakpoint=500, wide_direction="vertical", narrow_direction="horizontal", gap=4)

    assert panel.props == {
        "breakpoint": 500,
        "wideDirection": "vertical",
        "narrowDirection": "horizontal",
        "gap": 4,
    }
    with pytest.raises(ValueError, match="narrow_direction='diagonal' is not a valid Orientation"):
        ax.ResponsivePanel([ax.Text("A")], narrow_direction="diagonal")


class ChartWrapper:
    """Stands in for an object such as a chart that is not a widget but exposes one."""

    def __init__(self) -> None:
        self.widget = ax.Text("chart")


@pytest.mark.parametrize("factory", [lambda: ax.Stack([]), lambda: VBox([]), lambda: TabPanel([])], ids=["astryx", "box", "tabs"])
def test_assigning_widgets_unwraps_objects_exposing_a_widget(factory):
    wrapper = ChartWrapper()
    container = factory()

    container.widgets = [wrapper]

    assert container.widgets == [wrapper.widget]


def test_astryx_table_columns_can_be_assigned_before_rows() -> None:
    table = ax.Table([], [])

    table.columns = {"id": "Cycle", "delta": "Delta"}
    table.set_rows([{"id": "1", "delta": 12.5}])

    assert [(column["key"], column["header"]) for column in table.columns] == [("id", "Cycle"), ("delta", "Delta")]
    assert table.rows == [{"id": "1", "delta": 12.5}]


def test_astryx_hstack_and_vstack_fix_the_stack_direction() -> None:
    row = ax.HStack([ax.Text("a")], gap=1, justify="between")
    column = ax.VStack([ax.Text("b")], align="center", padding=3)

    assert (row.component_name, row.props) == (
        "Stack",
        {"direction": "horizontal", "gap": 1, "justify": "between"},
    )
    assert (column.component_name, column.props) == (
        "Stack",
        {"direction": "vertical", "gap": 2, "align": "center", "padding": 3},
    )


def test_astryx_status_widgets_map_their_keywords() -> None:
    start = datetime(2026, 10, 21, 9, 30)
    timer = ax.Timer(start, format="clock", color="primary")
    indicator = ax.Indicator("indeterminate", kind="checkbox", size="sm", disabled=True)
    nav_icon = ax.NavIcon("menu")
    view = ax.RichTextView("**bold**")

    assert timer.props == {"startTime": start.timestamp() * 1000, "format": "clock", "color": "primary"}
    assert (indicator.value, indicator.disabled, indicator.props) == (
        "indeterminate",
        True,
        {"kind": "checkbox", "size": "sm"},
    )
    assert (nav_icon.component_name, nav_icon.icon, nav_icon.props) == ("NavIcon", "menu", {})
    assert (view.component_name, view.text, view.props) == ("RichTextView", "**bold**", {})


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (lambda: ax.Indicator("on"), "value='on' is not a valid IndicatorState"),
        (lambda: ax.Indicator(kind="star"), "kind='star' is not a valid IndicatorKind"),
        (lambda: ax.Timer(format="hours"), "format='hours' is not a valid TimerFormat"),
        (lambda: ax.Toast(position="center"), "position='center' is not a valid ToastPosition"),
        (lambda: ax.AppShell(ax.Text("a"), variant="flat"), "variant='flat' is not a valid FrameVariant"),
        (lambda: ax.Layout(ax.Text("a"), height="full"), "height='full' is not a valid FrameHeight"),
        (lambda: ax.ComplexSelector(ax.Text("a"), label="x", variant="link"), "variant='link' is not a valid SelectorVariant"),
        (lambda: ax.OverflowList(["a"], collapse_from="middle"), "collapse_from='middle' is not a valid CollapseFrom"),
    ],
    ids=["indicator-state", "indicator-kind", "timer-format", "toast-position", "shell-variant", "layout-height", "selector-variant", "collapse-from"],
)
def test_astryx_new_widgets_reject_values_outside_their_enum(build, message) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}; use one of "):
        build()


def test_astryx_toast_sends_notifications_and_dismissals(monkeypatch: pytest.MonkeyPatch) -> None:
    toast = ax.Toast(position="topEnd", max_visible=3)
    sent: list[dict] = []
    monkeypatch.setattr(toast, "send", sent.append)

    first = toast.notify("Filled", toast_id="fill-1")
    second = toast.notify("Rejected", type="error", auto_hide=True, duration=2000)
    toast.dismiss(first)

    assert toast.props == {"position": "topEnd", "maxVisible": 3}
    assert first == "fill-1"
    assert re.fullmatch(r"[0-9a-f]{32}", second)
    assert sent == [
        {"type": "toast", "id": "fill-1", "body": "Filled", "toast_type": "info", "auto_hide": None, "duration": None},
        {"type": "toast", "id": second, "body": "Rejected", "toast_type": "error", "auto_hide": True, "duration": 2000},
        {"type": "toast-dismiss", "id": "fill-1"},
    ]


def test_astryx_navigation_widgets_keep_records_and_selection() -> None:
    menu = [{"label": "Settings", "value": "settings"}]
    side = ax.SideNav(
        ["Overview", {"type": "section", "title": "Desk", "items": [{"label": "Fills", "value": "fills", "icon": "check"}]}],
        "fills",
        heading="Desk",
        subheading="Paper",
        icon="menu",
        menu=menu,
        collapsible=True,
    )
    top = ax.TopNav(["Orders", {"label": "More", "items": ["Export"]}], "Orders", end=ax.Button("Help"), label="Main")
    steps = ax.Stepper(["Draft", {"label": "Send", "status": "error"}], 1, orientation="vertical", density="compact", navigable=True)
    actions = ax.OverflowList(["Refresh", {"label": "Export", "value": "export"}], max_visible=1, collapse_from="start", size="sm")

    assert (side.value, side.icon, side.props) == (
        "fills",
        "menu",
        {
            "items": ["Overview", {"type": "section", "title": "Desk", "items": [{"label": "Fills", "value": "fills", "icon": "check"}]}],
            "heading": "Desk",
            "subheading": "Paper",
            "menu": menu,
            "collapsible": True,
        },
    )
    assert (top.value, top.label, top.child_keys, top.props) == (
        "Orders",
        "Main",
        ["end"],
        {"items": ["Orders", {"label": "More", "items": ["Export"]}]},
    )
    assert (steps.value, steps.props) == (
        1,
        {
            "items": ["Draft", {"label": "Send", "status": "error"}],
            "orientation": "vertical",
            "density": "compact",
            "isNavigable": True,
        },
    )
    assert (actions.label, actions.props) == (
        "More",
        {
            "items": ["Refresh", {"label": "Export", "value": "export"}],
            "maxVisibleItems": 1,
            "collapseFrom": "start",
            "size": "sm",
        },
    )


def test_astryx_slot_containers_stack_widget_sequences() -> None:
    nav = ax.TopNav(["Home"])
    first, second = ax.Text("first"), ax.Text("second")
    shell = ax.AppShell([first, second], top_nav=nav, variant="surface", content_padding=4, height="auto")
    layout = ax.Layout(first, header=[second], end=ax.Text("end"), start_width=240, dividers=True)
    selector = ax.ComplexSelector([ax.Text("a"), ax.Text("b")], "AAPL", label="Symbol", trigger_label="Apple")

    content = shell.get_owner("content")
    assert shell.child_keys == ["content", "top_nav"]
    assert (content.component_name, content.props["direction"], content.widgets) == ("Stack", "vertical", [first, second])
    assert shell.get_owner("top_nav") is nav
    assert (shell.variant, shell.props) == ("surface", {"contentPadding": 4, "height": "auto"})
    assert layout.child_keys == ["content", "header", "end"]
    assert layout.get_owner("header") is second
    assert layout.props == {"startWidth": 240, "defaultHasDividers": True}
    assert (selector.value, selector.label, selector.child_keys, selector.props) == (
        "AAPL",
        "Symbol",
        ["content"],
        {"triggerLabel": "Apple"},
    )


def test_astryx_rich_text_editor_syncs_markdown_and_maps_keywords() -> None:
    changes: list[object] = []
    editor = ax.RichTextEditor(
        "# Plan",
        label="Notes",
        placeholder="Write",
        toolbar=False,
        size="sm",
        min_height=120,
        continuous_update=False,
        action_callbacks=[lambda _widget, value: changes.append(value)],
    )
    editor.value = "# Plan\n\nShip"

    assert (editor.component_name, editor.label, editor.continuous_update) == ("RichTextEditor", "Notes", False)
    assert editor.props == {"placeholder": "Write", "hasToolbar": False, "size": "sm", "minHeight": 120}
    assert changes == ["# Plan\n\nShip"]


VISUAL_CLASSES = [
    (prefix, name)
    for prefix, module in (("al", anylumino), ("ax", ax))
    for name in module.__all__
    if isinstance(getattr(module, name), type)
    and issubclass(getattr(module, name), ipywidgets.DOMWidget)
    and name not in {"ComponentWidget", "LayoutWidget", "Widget"}
]


@pytest.mark.parametrize(("prefix", "name"), VISUAL_CLASSES, ids=lambda value: value)
def test_docstring_example_builds_its_class(prefix: str, name: str) -> None:
    cls = getattr({"al": anylumino, "ax": ax}[prefix], name)
    match = re.search(r"^Examples\n-+\n```python\n(.*?)\n```", cls.__doc__ and inspect.cleandoc(cls.__doc__), re.S | re.M)

    assert match is not None
    widget = eval(match.group(1), {"al": anylumino, "ax": ax})
    assert type(widget).__name__ == name


def test_the_first_widget_of_a_bundle_sends_it_unasked(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(common, "_sent_bundles", set())
    monkeypatch.setattr(ax.Text, "send", lambda _widget, content, buffers=None: sent.append((content, buffers)))

    ax.Text("first")
    ax.Text("second")

    assert sent == [({"type": "anylumino-bundle"}, [_asset_path(ax.Text._bundle).read_bytes()])]


@pytest.mark.parametrize(("in_notebook", "unasked"), [(True, 0), (False, 1)], ids=["marimo", "marimo-imported"])
def test_marimo_gets_a_bundle_only_on_request(
    monkeypatch: pytest.MonkeyPatch, in_notebook: bool, unasked: int
) -> None:
    sent: list[dict] = []
    monkeypatch.setitem(sys.modules, "marimo", SimpleNamespace(running_in_notebook=lambda: in_notebook))
    monkeypatch.setattr(common, "_sent_bundles", set())
    monkeypatch.setattr(ax.Text, "send", lambda _widget, content, buffers=None: sent.append(content))

    widget = ax.Text("first")
    assert len(sent) == unasked

    widget._send_bundle(widget, {"type": "anylumino-bundle"}, None)
    assert len(sent) == unasked + 1


@pytest.mark.parametrize("widget_type", [TabPanel, Toolbar, DatePicker, ax.Text], ids=lambda cls: cls.__name__)
def test_shared_bundle_widgets_send_their_bundle_on_request(
    widget_type: type, monkeypatch: pytest.MonkeyPatch
) -> None:
    widget = widget_type("Run") if widget_type is ax.Text else widget_type()
    sent: list[dict] = []
    monkeypatch.setattr(widget, "send", lambda content, buffers: sent.append((content, buffers)))

    widget._send_bundle(widget, {"type": "search"}, None)
    widget._send_bundle(widget, {"type": "anylumino-bundle"}, None)

    compressed = _asset_path(widget_type._bundle).read_bytes()
    assert sent == [({"type": "anylumino-bundle"}, [compressed])]
    # The loader names the code it was built with, so a stale compressed file fails here.
    loader = _asset_path(widget_type._esm).read_text(encoding="utf-8")
    assert f":{hashlib.sha256(gzip.decompress(compressed)).hexdigest()[:16]}" in loader


_BUNDLE_WIDGETS = [
    (ax.Text, lambda: ax.Text("a")),
    (ax.Dialog, lambda: ax.Dialog(ax.Text("a"))),
    (TabPanel, lambda: TabPanel({"a": TextWidget("a")})),
    (SplitPanel, lambda: SplitPanel([TextWidget("a")])),
    (Toolbar, lambda: Toolbar()),
    (DatePicker, lambda: DatePicker()),
    (anylumino.Tabulator, lambda: anylumino.Tabulator([{"id": 1}])),
]


@pytest.mark.parametrize(("cls", "build"), _BUNDLE_WIDGETS, ids=[cls.__name__ for cls, _ in _BUNDLE_WIDGETS])
def test_a_bundle_carries_the_stylesheet_that_its_widget_models_leave_empty(cls: type, build) -> None:
    widget = build()
    state = widget.get_state()
    bundle = gzip.decompress(_asset_path(cls._bundle).read_bytes()).decode("utf-8")
    stylesheet = json.loads(bundle.rsplit("export const anyluminoStylesheet=", 1)[1].removesuffix(";\n"))

    assert state["_css"] == ""
    # The loader of the bundle takes this name as the sign to add the stylesheet.
    assert state["_anywidget_id"] == common.css_id(cls)
    assert f'const classStyle = "{common.css_id(cls)}";' in str(cls._esm)
    assert stylesheet == str(cls._css)
    assert "anylumino-" in stylesheet


def test_a_subclass_that_sets_its_own_css_syncs_it() -> None:
    class Plain(ax.Button):
        pass

    class Own(ax.Button):
        _css = ".own { color: red; }"

    class Extended(anylumino.Tabulator):
        _css = str(anylumino.Tabulator._css) + ".extra {}"

    class FromMixin:
        _css = ".mixin {}"

    class Mixed(FromMixin, ax.Button):
        pass

    assert Plain("Run").get_state()["_css"] == ""
    assert Own("Run").get_state()["_css"] == ".own { color: red; }"
    assert Extended([{"id": 1}]).get_state()["_css"] == str(anylumino.Tabulator._css) + ".extra {}"
    assert Mixed("Run").get_state()["_css"] == ".mixin {}"


def test_a_widget_given_its_own_style_name_syncs_the_stylesheet() -> None:
    state = anylumino.Tabulator([], _anywidget_id="mine").get_state()

    assert state["_anywidget_id"] == "mine"
    assert state["_css"] == str(anylumino.Tabulator._css)


def test_css_set_on_one_widget_keeps_the_name_of_its_class() -> None:
    button = ax.Button("Run")
    button._css = button._css + ".own {}"
    table = anylumino.Tabulator([{"id": 1}], _css=".own {}")

    assert button.get_state()["_css"] == table.get_state()["_css"] == ".own {}"
    assert button.get_state()["_anywidget_id"] == common.css_id(ax.Button)
    assert table.get_state()["_anywidget_id"] == common.css_id(anylumino.Tabulator)


def test_a_subclass_with_its_own_frontend_keeps_the_stylesheet_in_its_model() -> None:
    class Custom(ax.Button):
        _esm = "export default { render() {} }"

    assert Custom("Run").get_state()["_css"] == str(ax.Button._css)


@pytest.mark.parametrize(
    "build",
    [
        lambda: ax.NumberInput(5, label="Qty", label_hidden=True),
        lambda: ax.Slider(5, label="Risk", label_hidden=True),
        lambda: ax.MultiSelector(["a"], label="Fields", label_hidden=True),
        lambda: ax.DateInput("2026-10-21", label="Date", label_hidden=True),
        lambda: ax.DateRangeInput({"start": "2026-10-01", "end": "2026-10-21"}, label="Period", label_hidden=True),
        lambda: ax.DateTimeInput("2026-10-21T14:30", label="When", label_hidden=True),
        lambda: ax.TimeInput("14:30", label="Cutoff", label_hidden=True),
        lambda: ax.ComplexSelector(ax.Text("a"), label="Symbol", label_hidden=True),
    ],
    ids=["number", "slider", "multi-selector", "date", "date-range", "date-time", "time", "complex-selector"],
)
def test_astryx_inputs_hide_their_label_through_astryx(build) -> None:
    widget = build()

    assert widget.props["isLabelHidden"] is True
    assert "label_hidden" not in widget.props


@pytest.mark.parametrize("theme", list(ax.BundledTheme), ids=str)
def test_astryx_bundled_themes_ship_their_css_and_built_theme(theme: str) -> None:
    widget = ax.Theme([ax.Button("Run")], brand=ax.BuiltTheme(theme))
    stylesheet = _asset_path(ax.Widget._css).read_text(encoding="utf-8")
    bundle = gzip.decompress(_asset_path(ax.Widget._bundle).read_bytes()).decode("utf-8")

    assert widget.brand == {"name": theme.value, "built": True, "tokens": {}, "css": "", "components": {}}
    assert f"data-astryx-theme={theme.value}]" in stylesheet or f'data-astryx-theme="{theme.value}"]' in stylesheet
    assert f'name:"{theme.value}"' in bundle


def test_import_names_the_anywidget_version_when_the_model_id_lookup_is_missing() -> None:
    import subprocess
    import sys
    from importlib.metadata import version

    code = (
        "import sys, types\n"
        "import anywidget\n"
        "sys.modules['anywidget._descriptor'] = types.ModuleType('anywidget._descriptor')\n"
        "import anylumino\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert result.returncode == 1
    assert result.stderr.strip().splitlines()[-1] == (
        f"ImportError: anylumino cannot find the widget model id lookup in anywidget {version('anywidget')}; "
        "install an anywidget release that anylumino supports."
    )


@pytest.mark.parametrize(
    ("make_widget", "options", "value"),
    [
        (lambda: ax.Selector([1, 5, 10], value=5), ["1", "5", "10"], "5"),
        (lambda: ax.SelectionSlider([1, 2, 3]), ["1", "2", "3"], "1"),
        (lambda: ax.SelectionSlider([1, 2, 3], value=3), ["1", "2", "3"], "3"),
        (lambda: ax.MultiSelector([1, 2.5], value=[2.5]), ["1", "2.5"], ["2.5"]),
        (
            lambda: ax.RadioList([{"label": "One", "value": 1}], value=1, label="Pick"),
            [{"label": "One", "value": "1"}],
            "1",
        ),
        (lambda: ax.Selector({"Low": 1}, value=1), [{"label": "Low", "value": "1"}], "1"),
        (lambda: ax.Selector([("Low", 1)], value="1"), [{"label": "Low", "value": "1"}], "1"),
    ],
)
def test_option_values_and_selections_are_strings(make_widget, options, value) -> None:
    widget = make_widget()

    assert widget.items == options
    assert widget.value == value


@pytest.mark.parametrize(
    ("rows", "method", "row", "ids"),
    [
        ([{"a": 1}, {"a": 2}], "append_row", {"a": 3}, [0, 1, 2]),
        ([{"a": 1}, {"a": 2}], "prepend_row", {"a": 3}, [2, 0, 1]),
        ([[1, 2], [3, 4]], "append_row", [5, 6], ["0", "1", "2"]),
        ([[1, 2], [3, 4]], "prepend_row", [5, 6], ["2", "0", "1"]),
        (["x", "y"], "append_row", "z", ["0", "1", "2"]),
    ],
)
def test_table_adds_rows_with_generated_ids(rows, method, row, ids) -> None:
    table = ax.Table(rows)

    returned = getattr(table, method)(row)

    assert [item["id"] for item in table.rows] == ids
    assert returned == str(ids[0] if method == "prepend_row" else ids[-1])


def test_table_add_row_rejects_an_explicit_duplicate_id() -> None:
    table = ax.Table([{"id": "a", "v": 1}, {"id": "b", "v": 2}])

    with pytest.raises(ValueError, match="table row already exists: b"):
        table.append_row({"id": "b", "v": 3})

    assert [item["id"] for item in table.rows] == ["a", "b"]


def test_table_keeps_row_keys_outside_the_columns() -> None:
    table = ax.Table([{"id": "x", "a": 1, "selectable": False}, {"id": "y", "a": 2}], columns=["a"])

    assert table.rows == [{"a": 1, "selectable": False, "id": "x"}, {"a": 2, "id": "y"}]


def test_table_columns_widened_after_construction_show_existing_values() -> None:
    table = ax.Table([{"a": 1, "b": 2}], columns=["a"])

    table.columns = ["a", "b"]

    assert [column["key"] for column in table.columns] == ["a", "b"]
    assert table.rows == [{"a": 1, "b": 2, "id": 0}]


@pytest.mark.parametrize(("multiple", "opened", "remaining"), [(False, "a", ""), (True, ["a", "b"], ["b"])])
def test_astryx_accordion_drops_a_removed_child_from_its_open_keys(multiple, opened, remaining) -> None:
    accordion = ax.AccordionPanel({"a": ax.Text("A"), "b": ax.Text("B")}, open=opened, multiple=multiple)

    accordion.remove_widget("a")

    assert accordion.child_keys == ["b"]
    assert accordion.value == remaining
    assert accordion.open_keys == ([] if remaining == "" else remaining)


def test_astryx_accordion_runs_no_callback_while_it_is_built() -> None:
    calls = []

    accordion = ax.AccordionPanel(
        {"a": ax.Text("A"), "b": ax.Text("B")},
        callbacks=[lambda widget: calls.append("click")],
        action_callbacks=[lambda widget, value: calls.append(value)],
    )
    built = list(calls)
    accordion.open_key("b")

    assert built == []
    assert calls == ["b", "click"]


@pytest.mark.parametrize(
    ("picker", "assigned", "stored"),
    [
        (lambda: anylumino.DatePicker(), datetime(2026, 10, 22).date(), "2026-10-22"),
        (lambda: anylumino.TimePicker(), datetime(2026, 1, 1, 9, 45, 30).time(), "09:45:30"),
        (lambda: anylumino.DatetimePicker(), datetime(2026, 10, 22, 14, 30), "2026-10-22T14:30:00"),
    ],
)
@pytest.mark.parametrize("name", ["value", "min", "max"])
def test_native_pickers_store_assigned_dates_as_iso_strings(picker, assigned, stored, name) -> None:
    import json

    widget = picker()

    setattr(widget, name, assigned)

    assert getattr(widget, name) == stored
    assert json.loads(json.dumps(widget.get_state(name))) == {name: stored}


def test_native_picker_value_assigned_none_stays_none() -> None:
    picker = anylumino.DatePicker("2026-10-21")

    picker.value = None

    assert picker.value is None


def test_closing_a_tab_without_callbacks_removes_it() -> None:
    panel = TabPanel({"a": ax.Text("A"), "b": ax.Text("B")}, tabs_closable=True)
    panel._handle_frontend_message(panel, {"type": "close", "key": "a"}, None)

    assert panel.child_keys == ["b"]
    assert panel.tabs_closable is True


def test_closing_a_tab_calls_the_callbacks_which_decide() -> None:
    panel = TabPanel({"a": ax.Text("A"), "b": ax.Text("B")}, tabs_closable=True)
    calls = []
    panel.on_tab_close(lambda source, key: calls.append((source, key)))
    panel._handle_frontend_message(panel, {"type": "close", "key": "b"}, None)
    panel._handle_frontend_message(panel, {"type": "close", "key": "missing"}, None)

    assert calls == [(panel, "b")]
    assert panel.child_keys == ["a", "b"]


def test_clickable_list_reports_the_clicked_item_value() -> None:
    plain = ax.List(["Orders"])
    clickable = ax.List([{"label": "Orders", "value": "orders"}, "Fills"], clickable=True)
    clicked = []
    clickable.on_action(lambda _widget, value: clicked.append(value))
    clickable.value = "orders"

    assert "clickable" not in plain.props
    assert clickable.props["clickable"] is True
    assert clicked == ["orders"]
