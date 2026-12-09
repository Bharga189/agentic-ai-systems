"""HTML rendering. One self-contained document per page, no build step."""

from __future__ import annotations

import html
import time
from typing import Any

from app.providers import ProviderRegistry

CURRENCY = "$"

_STYLE = """
    :root { color-scheme: light dark; }
    body { font-family: system-ui, sans-serif; margin: 2.5rem auto; max-width: 52rem; padding: 0 1rem; }
    header { display: flex; justify-content: space-between; align-items: baseline; gap: 1rem; }
    h1 { font-size: 1.5rem; margin: 0; }
    h2 { font-size: 1.1rem; margin-top: 2rem; }
    a { color: inherit; }
    table { border-collapse: collapse; width: 100%; margin-top: .75rem; }
    th, td { text-align: left; padding: .5rem .4rem; border-bottom: 1px solid #8884; vertical-align: top; }
    .price { font-variant-numeric: tabular-nums; font-weight: 600; white-space: nowrap; }
    .sku, .hint, .meta { opacity: .65; font-size: .85rem; }
    .search { display: flex; gap: .5rem; margin: 1.25rem 0; }
    .search input { flex: 1; padding: .6rem .7rem; font-size: 1rem; }
    button { padding: .55rem .9rem; font-size: .95rem; cursor: pointer; }
    .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr)); gap: .75rem; margin-top: .75rem; }
    .card { border: 1px solid #8884; border-radius: .6rem; padding: .8rem; }
    .card.connected { border-color: #2e9e5b; }
    .card.disabled { opacity: .5; }
    .badge { font-size: .75rem; text-transform: uppercase; letter-spacing: .04em; }
    .ok { color: #2e9e5b; } .warn { color: #c9821a; } .bad { color: #c0392b; }
    tr.out { opacity: .55; }
"""


def money(cents: int) -> str:
    return f"{CURRENCY}{cents / 100:,.2f}"


def _e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _ago(epoch: float) -> str:
    if not epoch:
        return "never"
    seconds = max(0, int(time.time() - epoch))
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    return f"{seconds // 3600}h ago"


def _layout(title: str, body: str, user: str | None) -> str:
    account = (
        f'<span class="meta">{_e(user)}</span> · <a href="/logout">Sign out</a>'
        if user
        else '<a href="/login">Sign in</a>'
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_e(title)} · __PROJECT_NAME__</title>
  <style>{_STYLE}</style>
</head>
<body>
  <header>
    <h1><a href="/" style="text-decoration:none">__PROJECT_NAME__</a></h1>
    <div class="meta">{account}</div>
  </header>
  {body}
  <p class="meta">Prices arrive from allowed apps through signed webhooks; this site never calls their APIs.</p>
</body>
</html>
"""


def index_page(
    user: str | None,
    cards: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> str:
    if user:
        search = """
  <form class="search" method="get" action="/search">
    <input type="search" name="q" placeholder="Search an item: milk, bread, eggs…" required />
    <button type="submit">Compare prices</button>
  </form>"""
    else:
        search = '<p class="hint"><a href="/login">Sign in</a> to compare prices across the apps you have connected.</p>'

    rendered_cards = []
    for card in cards:
        classes = "card"
        if card["connected"]:
            classes += " connected"
        if not card["enabled"]:
            classes += " disabled"
        if not card["enabled"]:
            action = '<span class="badge bad">disabled in allowlist</span>'
            status = "not searched"
        elif card["connected"]:
            action = (
                f'<form method="post" action="/providers/{_e(card["id"])}/disconnect">'
                '<button type="submit">Disconnect</button></form>'
            )
            status = '<span class="badge ok">connected</span>'
        elif user:
            action = (
                f'<form method="post" action="/providers/{_e(card["id"])}/connect">'
                '<button type="submit">Connect</button></form>'
            )
            status = '<span class="badge warn">not connected</span>'
        else:
            action = ""
            status = '<span class="badge warn">sign in to connect</span>'
        rendered_cards.append(
            f"""    <div class="{classes}">
      <div><strong>{_e(card['name'])}</strong></div>
      <div class="meta">{_e(card['items'])} items · ~{int(card['eta_minutes'])} min · updated {_ago(card['updated_at'])}</div>
      <div style="margin-top:.6rem">{status} {action}</div>
    </div>"""
        )

    item_rows = "".join(
        f"<tr><td>{int(item['id'])}</td><td>{_e(item['name'])}</td></tr>" for item in items
    ) or '<tr><td colspan="2" class="meta">No tracked items yet.</td></tr>'

    body = f"""
  <h2>Search one item, see every price</h2>
  {search}
  <h2>Allowed apps</h2>
  <div class="cards">
{chr(10).join(rendered_cards) or '    <p class="meta">No providers configured.</p>'}
  </div>
  <h2>Tracked items</h2>
  <table><thead><tr><th>ID</th><th>Item</th></tr></thead><tbody>{item_rows}</tbody></table>
"""
    return _layout("Compare", body, user)


def results_page(
    query: str,
    rows: list[dict[str, Any]],
    registry: ProviderRegistry,
    errors: dict[str, str],
    user: str | None,
) -> str:
    if rows:
        offered = "".join(
            f"""        <tr class="{'out' if not row['in_stock'] else ''}">
          <td><input type="radio" name="choice" value="{_e(row['provider_id'])}|{_e(row['sku'])}|{int(row['price_cents'])}" {"disabled" if not row["in_stock"] else "required"} /></td>
          <td>{_e(registry.name(row['provider_id']))}</td>
          <td>{_e(row['name'])}<br /><span class="sku">{_e(row['sku'])}</span></td>
          <td class="price">{money(row['price_cents'])}</td>
          <td>{'in stock' if row['in_stock'] else 'out of stock'}</td>
          <td class="meta">~{int(registry.eta_minutes(row['provider_id']))} min<br />{_ago(row['updated_at'])}</td>
        </tr>"""
            for row in rows
        )
        table = f"""
  <form method="post" action="/orders">
    <table>
      <thead><tr><th></th><th>App</th><th>Item</th><th>Price</th><th>Stock</th><th>Delivery</th></tr></thead>
      <tbody>
{offered}
      </tbody>
    </table>
    <p style="margin-top:1rem"><button type="submit">Place order with the selected app</button></p>
  </form>"""
    else:
        table = '<p class="meta">No allowed app has a matching item right now.</p>'

    error_block = ""
    if errors:
        entries = "".join(
            f"<li>{_e(registry.name(pid))}: {_e(message)}</li>" for pid, message in errors.items()
        )
        error_block = f'<p class="bad">Some apps could not be searched:</p><ul class="meta">{entries}</ul>'

    body = f"""
  <h2>{len(rows)} offer{'s' if len(rows) != 1 else ''} for “{_e(query)}”</h2>
  <p class="meta"><a href="/">← new search</a></p>
  {error_block}
  {table}
"""
    return _layout(f"Prices for {query}", body, user)


def order_page(order: dict[str, Any], registry: ProviderRegistry, user: str | None) -> str:
    eta = f"~{int(order['eta_minutes'])} minutes" if order.get("eta_minutes") is not None else "pending"
    body = f"""
  <h2>Order {_e(order['id'])}</h2>
  <table>
    <tr><th>App</th><td>{_e(registry.name(order['provider_id']))}</td></tr>
    <tr><th>Item</th><td>{_e(order['name'])} <span class="sku">{_e(order['sku'])}</span></td></tr>
    <tr><th>Price</th><td class="price">{money(order['price_cents'])}</td></tr>
    <tr><th>Status</th><td><strong>{_e(order['status'])}</strong></td></tr>
    <tr><th>Delivery</th><td>{_e(eta)}</td></tr>
  </table>
  <p class="meta">Status updates arrive from the app by webhook.</p>
  <p><a href="/">← back to search</a></p>
"""
    return _layout(f"Order {order['id']}", body, user)


def login_page(notice: str = "") -> str:
    message = f'<p class="bad">{_e(notice)}</p>' if notice else ""
    body = f"""
  <h2>Sign in</h2>
  {message}
  <form method="post" action="/login">
    <p><label>Email<br /><input type="email" name="email" required autofocus /></label></p>
    <p><label>Password<br /><input type="password" name="password" required /></label></p>
    <p><button type="submit">Sign in</button></p>
  </form>
  <p class="meta">Demo account: demo@shop.test / hunter2!</p>
"""
    return _layout("Sign in", body, None)


def error_page(status: int, message: str, user: str | None = None) -> str:
    body = f"""
  <h2>{status}</h2>
  <p>{_e(message)}</p>
  <p><a href="/">← back</a></p>
"""
    return _layout(str(status), body, user)
