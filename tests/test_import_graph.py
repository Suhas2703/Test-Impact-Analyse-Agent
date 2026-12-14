from pathlib import Path

from app.agents.graph import ImportGraphBuilder
from app.agents.impact import ImpactAnalysisAgent
from app.models.common import ChangedFile


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_python_absolute_relative_and_src_layout(tmp_path: Path) -> None:
    _write(tmp_path, "src/shop/__init__.py", "")
    _write(tmp_path, "src/shop/pricing.py", "def price():\n    return 1\n")
    _write(tmp_path, "src/shop/cart.py", "from .pricing import price\n")
    _write(tmp_path, "src/shop/checkout.py", "from shop import cart\n")
    _write(tmp_path, "tests/test_checkout.py", "import shop.checkout\n")

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.imports["src/shop/cart.py"] == {"src/shop/pricing.py"}
    assert graph.imports["src/shop/checkout.py"] == {"src/shop/cart.py"}
    assert graph.imports["tests/test_checkout.py"] == {"src/shop/checkout.py"}

    hits = graph.dependents("src/shop/pricing.py")
    assert hits["tests/test_checkout.py"].depth == 3
    assert hits["tests/test_checkout.py"].chain == (
        "src/shop/pricing.py",
        "src/shop/cart.py",
        "src/shop/checkout.py",
        "tests/test_checkout.py",
    )


def test_python_ignores_stdlib_and_third_party(tmp_path: Path) -> None:
    _write(tmp_path, "app/main.py", "import os\nimport requests\nfrom typing import Any\n")

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.edge_count == 0


def test_javascript_relative_imports(tmp_path: Path) -> None:
    _write(tmp_path, "src/api/client.ts", "export const get = () => 1;\n")
    _write(tmp_path, "src/api/index.ts", "export * from './client';\n")
    _write(tmp_path, "src/cart.js", "const api = require('./api');\nimport React from 'react';\n")
    _write(tmp_path, "tests/cart.test.js", "import { add } from '../src/cart.js';\n")

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.imports["src/api/index.ts"] == {"src/api/client.ts"}
    assert graph.imports["src/cart.js"] == {"src/api/index.ts"}
    assert graph.imports["tests/cart.test.js"] == {"src/cart.js"}
    assert graph.dependents("src/api/client.ts")["tests/cart.test.js"].depth == 3


def test_java_imports_and_same_package_references(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/main/java/com/acme/billing/Invoice.java",
        "package com.acme.billing;\npublic class Invoice {}\n",
    )
    _write(
        tmp_path,
        "src/main/java/com/acme/billing/BillingService.java",
        "package com.acme.billing;\n"
        "public class BillingService { Invoice create() { return null; } }\n",
    )
    _write(
        tmp_path,
        "src/test/java/com/acme/billing/BillingServiceTest.java",
        "package com.acme.billing;\nclass BillingServiceTest { BillingService s; }\n",
    )
    _write(
        tmp_path,
        "src/test/java/com/acme/web/InvoiceControllerTest.java",
        "package com.acme.web;\nimport com.acme.billing.Invoice;\nclass InvoiceControllerTest {}\n",
    )

    graph = ImportGraphBuilder().build(tmp_path)
    hits = graph.dependents("src/main/java/com/acme/billing/Invoice.java")

    assert hits["src/main/java/com/acme/billing/BillingService.java"].depth == 1
    assert hits["src/test/java/com/acme/billing/BillingServiceTest.java"].depth == 2
    assert hits["src/test/java/com/acme/web/InvoiceControllerTest.java"].depth == 1


def test_ignored_directories_are_not_scanned(tmp_path: Path) -> None:
    _write(tmp_path, "node_modules/lib/index.js", "require('../../src/a');\n")
    _write(tmp_path, "src/a.js", "module.exports = 1;\n")

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.files == {"src/a.js"}


def test_impact_uses_graph_when_names_do_not_match(tmp_path: Path) -> None:
    _write(tmp_path, "app/__init__.py", "")
    _write(tmp_path, "app/money.py", "def round_cents(value):\n    return round(value, 2)\n")
    _write(tmp_path, "app/orders.py", "from app.money import round_cents\n")
    _write(
        tmp_path,
        "tests/test_checkout_flow.py",
        "from app.orders import *\n\ndef test_places_order():\n    assert True\n",
    )
    _write(tmp_path, "tests/test_unrelated.py", "def test_other():\n    assert True\n")

    response = ImpactAnalysisAgent().analyze(str(tmp_path), [ChangedFile(path="app/money.py")])

    names = [item.test.name for item in response.directly_impacted_tests]
    assert names == ["test_places_order"]
    impacted = response.directly_impacted_tests[0]
    assert impacted.reason == "Depends on changed file app/money.py through 2 imports."
    assert any(
        item.kind == "import_graph"
        and item.value == "tests/test_checkout_flow.py -> app/orders.py -> app/money.py"
        for item in impacted.evidence
    )
    assert not response.indirectly_impacted_tests
    assert response.coverage_gaps == []
