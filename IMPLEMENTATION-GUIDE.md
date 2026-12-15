# ShopEase application implementation

This bundle reconciles the existing User, Order, Payment and Notification services; adds Product Catalog and Cart/Checkout services; adds service-to-service inventory reservation and order confirmation; and replaces the profile-only React screen with registration, login, catalog, search/category filters, cart, mock checkout, order history, notifications and profile.

## Run
1. Copy `.env.example` to `.env` and set strong random secrets.
2. Run `podman compose up -d --build` from repository root.
3. Open `http://localhost:5173` (or the forwarded Killercoda port 5173).
4. Register using a password of at least 12 characters. Phone is optional but, if supplied, must be international format such as `+919876543210`.
5. Add products to cart and checkout. The checkout selector can simulate success or failure; it does not charge money.

Gateway is exposed on port 8084. The frontend calls `/api/*`, which Vite proxies to the gateway and strips `/api`.

## Important
- Compose uses named volumes for each SQLite database. Do not run `podman compose down -v` unless you intentionally want to erase application data.
- Payment is a mock simulation only.
- Product inventory is reserved atomically before order/payment processing. On a simulated failed payment, the pending order is cancelled, reserved inventory is released and the cart is retained.
- Notifications are best-effort after a successful checkout; an unavailable notification service does not reverse a paid order.
