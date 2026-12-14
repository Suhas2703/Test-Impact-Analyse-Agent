from pathlib import Path

from app.agents.graph import ImportGraphBuilder
from app.agents.impact import ImpactAnalysisAgent
from app.agents.test_discovery import TestDiscoveryAgent, parse_robot
from app.models.common import ChangedFile, TestFramework


def _write(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _by_name(tests):
    return {test.name: test for test in tests}


# --- Robot Framework -----------------------------------------------------------

ROBOT_SUITE = """*** Settings ***
Library           SeleniumLibrary
Library           ../libs/CartLibrary.py
Resource          ${CURDIR}/resources/common.resource
Test Tags         regression

*** Variables ***
${SKU}            ABC-123

*** Test Cases ***
Add Item To Cart
    [Tags]    smoke    cart
    Open Shop
    ${count}=    Add Item To Cart Via Api    ${SKU}
    Should Be Equal    ${count}    1

Checkout Empty Cart Fails
    Open Shop
    GET On Session    shop    /api/checkout
    FOR    ${i}    IN RANGE    2
        Log    ${i}
    END

*** Keywords ***
Open Shop
    Open Browser    http://localhost    chrome
    Given Login As Customer
"""


def test_robot_parsing_and_discovery(tmp_path: Path) -> None:
    _write(tmp_path, "atest/cart.robot", ROBOT_SUITE)

    parsed = parse_robot(ROBOT_SUITE)
    tests = _by_name(TestDiscoveryAgent().discover(str(tmp_path)))

    assert parsed["imports"] == [
        ("library", "SeleniumLibrary"),
        ("library", "../libs/CartLibrary.py"),
        ("resource", "${CURDIR}/resources/common.resource"),
    ]
    assert set(tests) == {"Add Item To Cart", "Checkout Empty Cart Fails"}
    add = tests["Add Item To Cart"]
    assert add.framework == TestFramework.robot_framework
    assert add.suite == "Cart"
    assert add.tags == ["cart", "regression", "smoke"]
    # Keywords are normalised; user keywords are expanded to what they call.
    assert {"additemtocartviaapi", "openshop", "openbrowser", "loginascustomer"} <= set(
        add.references
    )
    assert tests["Checkout Empty Cart Fails"].url_paths == ["/api/checkout"]


def test_robot_keyword_change_in_python_library_selects_robot_test(tmp_path: Path) -> None:
    _write(tmp_path, "atest/cart.robot", ROBOT_SUITE)
    _write(
        tmp_path,
        "libs/CartLibrary.py",
        "class CartLibrary:\n"  # 1
        "    def add_item_to_cart_via_api(self, sku):\n"  # 2
        "        return 1\n"  # 3
        "\n"  # 4
        "    def clear_cart(self):\n"  # 5
        "        return 0\n",  # 6
    )
    patch = (
        "@@ -2,2 +2,2 @@\n"
        "     def add_item_to_cart_via_api(self, sku):\n"
        "-        return 1\n"
        "+        return 2\n"
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path), [ChangedFile(path="libs/CartLibrary.py", patch=patch)]
    )

    by_name = {item.test.name: item for item in response.directly_impacted_tests}
    # Both tests import the library file (graph); the one calling the keyword also has a symbol hit.
    assert set(by_name) == {"Add Item To Cart", "Checkout Empty Cart Fails"}
    kinds = {evidence.kind for evidence in by_name["Add Item To Cart"].evidence}
    assert {"import_graph", "symbol"} <= kinds
    other_kinds = {evidence.kind for evidence in by_name["Checkout Empty Cart Fails"].evidence}
    assert "symbol" not in other_kinds


def test_robot_resource_and_library_edges(tmp_path: Path) -> None:
    _write(tmp_path, "atest/cart.robot", ROBOT_SUITE)
    _write(
        tmp_path, "atest/resources/common.resource", "*** Keywords ***\nNoop\n    No Operation\n"
    )
    _write(tmp_path, "libs/CartLibrary.py", "class CartLibrary:\n    pass\n")
    _write(tmp_path, "atest/module_lib.robot", "*** Settings ***\nLibrary    shop.keywords\n")
    _write(tmp_path, "shop/keywords.py", "def noop():\n    pass\n")

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.imports["atest/cart.robot"] == {
        "atest/resources/common.resource",
        "libs/CartLibrary.py",
    }
    assert graph.imports["atest/module_lib.robot"] == {"shop/keywords.py"}


# --- Karate ------------------------------------------------------------------------

KARATE_FEATURE = """@api
Feature: Orders API

  Background:
    * url baseUrl
    * def util = Java.type('com.acme.orders.OrderFixtures')

  @smoke
  Scenario: fetch an order
    Given path 'orders', orderId
    When method get
    Then status 200

  Scenario Outline: create order for <sku>
    Given path '/orders'
    And request { sku: '<sku>' }
    When method post
    * call read('classpath:common/auth.feature')
    Examples:
      | sku |
      | A1  |
"""

ORDER_CONTROLLER = """package com.acme.orders;

@RestController
@RequestMapping("/orders")
public class OrderController {
    @GetMapping("/{id}")
    public Order get(@PathVariable String id) {
        return repository.find(id);
    }

    @PostMapping
    public Order create(@RequestBody Order order) {
        return repository.save(order);
    }
}
"""


def test_karate_discovery(tmp_path: Path) -> None:
    _write(tmp_path, "src/test/java/orders/orders.feature", KARATE_FEATURE)

    tests = _by_name(TestDiscoveryAgent().discover(str(tmp_path)))

    assert set(tests) == {"fetch an order", "create order for <sku>"}
    fetch = tests["fetch an order"]
    assert fetch.framework == TestFramework.karate
    assert fetch.suite == "Orders API"
    assert fetch.tags == ["api", "smoke"]
    assert fetch.url_paths == ["/orders/{param}"]
    assert tests["create order for <sku>"].url_paths == ["/orders"]
    assert "orderfixtures" in fetch.references


def test_spring_endpoint_change_selects_karate_scenario(tmp_path: Path) -> None:
    _write(tmp_path, "src/test/java/orders/orders.feature", KARATE_FEATURE)
    _write(tmp_path, "src/main/java/com/acme/orders/OrderController.java", ORDER_CONTROLLER)
    patch = (
        "@@ -6,4 +6,4 @@\n"
        '     @GetMapping("/{id}")\n'
        "     public Order get(@PathVariable String id) {\n"
        "-        return repository.find(id);\n"
        "+        return repository.findActive(id);\n"
        "     }\n"
    )

    response = ImpactAnalysisAgent().analyze(
        str(tmp_path),
        [ChangedFile(path="src/main/java/com/acme/orders/OrderController.java", patch=patch)],
    )

    names = [item.test.name for item in response.indirectly_impacted_tests]
    assert names == ["fetch an order"]
    assert response.indirectly_impacted_tests[0].reason == (
        "Calls changed API route /orders/{id} (called as /orders/{param})."
    )


def test_karate_graph_edges(tmp_path: Path) -> None:
    _write(tmp_path, "src/test/java/orders/orders.feature", KARATE_FEATURE)
    _write(tmp_path, "src/test/resources/common/auth.feature", "Feature: auth\n")
    _write(
        tmp_path,
        "src/test/java/com/acme/orders/OrderFixtures.java",
        "package com.acme.orders;\npublic class OrderFixtures {}\n",
    )

    graph = ImportGraphBuilder().build(tmp_path)

    assert graph.imports["src/test/java/orders/orders.feature"] == {
        "src/test/resources/common/auth.feature",
        "src/test/java/com/acme/orders/OrderFixtures.java",
    }


def test_cucumber_feature_without_karate_steps(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "features/login.feature",
        "Feature: Login\n  Scenario: valid user logs in\n    Given a registered user\n"
        "    When they log in\n    Then they see the dashboard\n",
    )

    [test] = TestDiscoveryAgent().discover(str(tmp_path))

    assert test.framework == TestFramework.cucumber
    assert test.name == "valid user logs in"


# --- Appium -------------------------------------------------------------------------


def test_appium_is_detected_across_languages(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/test/java/com/acme/LoginScreenTest.java",
        "import io.appium.java_client.AppiumDriver;\nimport org.testng.annotations.Test;\n"
        "class LoginScreenTest {\n  @Test\n  public void logsIn() {}\n}\n",
    )
    _write(
        tmp_path,
        "tests/test_mobile_login.py",
        "from appium import webdriver\n\ndef test_mobile_login():\n    assert webdriver\n",
    )
    _write(
        tmp_path,
        "atest/mobile.robot",
        "*** Settings ***\nLibrary    AppiumLibrary\n\n*** Test Cases ***\nOpen App\n"
        "    Open Application    http://localhost:4723\n",
    )
    _write(
        tmp_path,
        "e2e/login.e2e.js",
        "const caps = { 'appium:automationName': 'UiAutomator2' };\n"
        "describe('mobile login', () => { it('works', () => {}); });\n",
    )

    frameworks = {
        test.name: test.framework for test in TestDiscoveryAgent().discover(str(tmp_path))
    }

    assert frameworks == {
        "logsIn": TestFramework.appium,
        "test_mobile_login": TestFramework.appium,
        "Open App": TestFramework.appium,
        "mobile login": TestFramework.appium,
        "works": TestFramework.appium,
    }


def test_appium_screen_objects_are_dependencies(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "src/test/java/com/acme/CheckoutTest.java",
        "import io.appium.java_client.AppiumDriver;\n"
        "class CheckoutTest {\n  CheckoutScreen screen;\n  @Test\n  void paysWithCard() {}\n}\n",
    )

    [test] = TestDiscoveryAgent().discover(str(tmp_path))

    assert "CheckoutScreen" in test.dependencies
