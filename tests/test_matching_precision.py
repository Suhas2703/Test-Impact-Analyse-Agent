from pathlib import Path

from app.agents.impact import ImpactAnalysisAgent
from app.agents.matching import routes_match, stem_matches
from app.agents.test_discovery import TestDiscoveryAgent
from app.core.diff import changed_line_numbers
from app.models.common import ChangedFile, TestFramework


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _names(response) -> list[str]:
    return [
        item.test.name
        for item in [*response.directly_impacted_tests, *response.indirectly_impacted_tests]
    ]


# --- diff parsing -----------------------------------------------------------------


def test_changed_line_numbers_tracks_additions_and_deletions() -> None:
    patch = (
        "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
        "@@ -1,4 +1,4 @@\n line1\n-old2\n+new2\n line3\n"
        "@@ -10,3 +10,2 @@\n line10\n-gone11\n line12\n"
    )

    assert changed_line_numbers(patch) == {2, 11}


# --- only symbols inside changed hunks count --------------------------------------


def test_only_symbols_in_changed_hunks_are_matched(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "shop/pricing.py",
        "def apply_discount(total):\n"  # 1
        "    return total * 0.9\n"  # 2
        "\n"  # 3
        "def calculate_shipping(weight):\n"  # 4
        "    return weight * 2\n",  # 5
    )
    _write(
        tmp_path,
        "tests/test_discounts.py",
        "def test_discount():\n    assert apply_discount(10) == 9\n",
    )
    _write(
        tmp_path,
        "tests/test_shipping.py",
        "def test_shipping_cost():\n    assert calculate_shipping(1) == 2\n",
    )
    patch = (
        "@@ -4,2 +4,2 @@\n"
        " def calculate_shipping(weight):\n"
        "-    return weight * 2\n"
        "+    return weight * 3\n"
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path), [ChangedFile(path="shop/pricing.py", patch=patch)]
    )

    assert _names(response) == ["test_shipping_cost"]
    assert response.indirectly_impacted_tests[0].reason == (
        "References changed symbol(s): calculate_shipping."
    )


# --- generic names and substrings no longer match ---------------------------------


def test_generic_file_names_do_not_match_everything(tmp_path: Path) -> None:
    _write(tmp_path, "src/utils.py", "def slugify(text):\n    return text\n")
    _write(tmp_path, "tests/test_utils_free.py", "def test_utils_are_free():\n    assert True\n")
    _write(tmp_path, "tests/test_app.py", "import app\n\ndef test_app_starts():\n    assert True\n")

    response = ImpactAnalysisAgent().analyze(str(tmp_path), [ChangedFile(path="src/utils.py")])

    assert _names(response) == []
    assert [gap.description for gap in response.coverage_gaps] == [
        "No matching tests found for src/utils.py"
    ]


def test_stem_match_uses_whole_words() -> None:
    assert stem_matches("cart_service", "tests/test_cart_service.py")
    assert stem_matches("CartService", "CartServiceTest")
    assert not stem_matches("cart", "tests/test_discarted_items.py")
    assert not stem_matches("index", "tests/index.test.js")


def test_keyword_overlap_alone_is_not_a_recommendation(tmp_path: Path) -> None:
    _write(tmp_path, "billing/ledger.py", "def total():\n    return 1\n")
    _write(
        tmp_path, "tests/test_reports.py", "def test_monthly_invoice_report():\n    assert True\n"
    )
    patch = "@@ -1,2 +1,2 @@\n def total():\n-    return 1\n+    return 2  # monthly invoice\n"

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path), [ChangedFile(path="billing/ledger.py", patch=patch)]
    )

    assert _names(response) == []


# --- changed tests and fixtures ------------------------------------------------


def test_changed_test_file_is_run_immediately(tmp_path: Path) -> None:
    _write(tmp_path, "tests/test_login.py", "def test_login():\n    assert True\n")

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path), [ChangedFile(path="tests/test_login.py")]
    )

    [item] = response.directly_impacted_tests
    assert item.confidence == 100
    assert item.bucket == "run_immediately"
    assert item.reason == "Test file itself changed."
    assert response.coverage_gaps == []


def test_changed_conftest_selects_tests_below_it(tmp_path: Path) -> None:
    _write(tmp_path, "tests/api/conftest.py", "import pytest\n")
    _write(tmp_path, "tests/api/test_orders.py", "def test_orders():\n    assert True\n")
    _write(tmp_path, "tests/ui/test_home.py", "def test_home():\n    assert True\n")

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path), [ChangedFile(path="tests/api/conftest.py")]
    )

    assert _names(response) == ["test_orders"]


def test_changed_page_object_selects_tests_importing_it(tmp_path: Path) -> None:
    _write(tmp_path, "tests/pages/login_page.py", "class LoginPage:\n    pass\n")
    _write(
        tmp_path,
        "tests/test_login.py",
        "from tests.pages.login_page import LoginPage\n\ndef test_login():\n    assert LoginPage\n",
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path), [ChangedFile(path="tests/pages/login_page.py")]
    )

    assert _names(response) == ["test_login"]
    assert response.directly_impacted_tests[0].reason == (
        "Imports changed file tests/pages/login_page.py directly."
    )


# --- API routes -------------------------------------------------------------------


def test_route_matching() -> None:
    assert routes_match("/api/users/{id}", "/api/users/42")
    assert routes_match("/api/users/{id}", "/users/{param}")  # baseUrl already holds /api
    assert routes_match("/cart/:id/items", "https://shop.test/cart/7/items?x=1")
    assert not routes_match("/api/users/{id}", "/api/orders/42")
    assert not routes_match("/{id}", "/anything")
    assert not routes_match("/orders/:id", "/refunds")  # wildcard alone is not a match


def test_api_route_change_selects_test_calling_it(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "server/routes/orders.js",
        "const router = require('express').Router();\n"  # 1
        "router.get('/orders/:id', (req, res) => {\n"  # 2
        "  res.json({ id: req.params.id });\n"  # 3
        "});\n"  # 4
        "router.post('/refunds', (req, res) => res.sendStatus(201));\n",  # 5
    )
    _write(
        tmp_path,
        "tests/order-lookup.test.js",
        "test('looks up an order', async () => {\n"
        "  const res = await request(server).get('/orders/123');\n"
        "  expect(res.status).toBe(200);\n"
        "});\n",
    )
    _write(
        tmp_path,
        "tests/refunds.test.js",
        "test('creates refund', async () => {\n  await request(server).post('/refunds');\n});\n",
    )
    patch = (
        "@@ -2,3 +2,3 @@\n"
        " router.get('/orders/:id', (req, res) => {\n"
        "-  res.json({ id: req.params.id });\n"
        "+  res.json({ id: req.params.id, ok: true });\n"
        " });\n"
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path), [ChangedFile(path="server/routes/orders.js", patch=patch)]
    )

    assert _names(response) == ["looks up an order"]
    assert response.indirectly_impacted_tests[0].reason.startswith(
        "Calls changed API route /orders/:id"
    )


# --- discovery --------------------------------------------------------------------


def test_discovers_java_maven_layout_jest_dunder_tests_and_colocated_specs(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/test/java/com/acme/CartServiceTest.java",
        "import org.junit.jupiter.api.Test;\n"
        "class CartServiceTest {\n"
        "  @Test\n  void addsItem() {}\n"
        '  @Test @DisplayName("x")\n  public void removesItem() throws Exception {}\n'
        "  @ParameterizedTest\n  void parameterised(int value) {}\n"
        "}\n",
    )
    _write(tmp_path, "web/src/__tests__/Cart.js", "it('renders cart', () => {});\n")
    _write(tmp_path, "web/src/components/Button.spec.tsx", "test('clicks', () => {});\n")
    _write(tmp_path, "web/src/components/Button.tsx", "export const Button = () => null;\n")
    _write(tmp_path, "tests/conftest.py", "def test_like_helper():\n    pass\n")
    _write(tmp_path, "tests/__init__.py", "")
    _write(tmp_path, "tests/helpers.js", "export const helper = () => 1;\n")
    _write(tmp_path, "test_root_level.py", "def test_ignored():\n    pass\n")

    tests = TestDiscoveryAgent().discover(str(tmp_path))
    found = sorted((Path(test.file_path).name, test.name) for test in tests)

    assert found == [
        ("Button.spec.tsx", "clicks"),
        ("Cart.js", "renders cart"),
        ("CartServiceTest.java", "addsItem"),
        ("CartServiceTest.java", "parameterised"),
        ("CartServiceTest.java", "removesItem"),
    ]
    java = next(test for test in tests if test.name == "addsItem")
    assert java.framework == TestFramework.junit


def test_framework_detection_is_not_fooled_by_substrings(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "tests/form.spec.js",
        "import { test } from 'vitest';\n"
        "test('submit(form) uses policy.cyclic', () => { submit(form); policy.cyclic(); });\n",
    )

    [test] = TestDiscoveryAgent().discover(str(tmp_path))

    assert test.framework == TestFramework.vitest
