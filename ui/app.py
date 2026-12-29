"""
ui/app.py

Streamlit front-end for Pharmacy Expiry Rescue.
Talks exclusively to the FastAPI backend over HTTP — no direct DB access.
Designed to stay simple and clear for a non-technical pharmacy owner.
"""

from __future__ import annotations

import os

import httpx
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000/api/v1").rstrip("/")
TIMEOUT_SECONDS = 30.0

st.set_page_config(page_title="Pharmacy Expiry Rescue", layout="wide")


def _headers(owner_key: str = "") -> dict[str, str]:
    key = owner_key.strip()
    return {"X-Owner-API-Key": key} if key else {}


def _api_request(
    method: str,
    path: str,
    *,
    owner_key: str = "",
    **kwargs,
) -> httpx.Response | None:
    url = f"{API_BASE_URL}{path}"
    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
            return client.request(method, url, headers=_headers(owner_key), **kwargs)
    except Exception as exc:
        st.error(f"Could not reach backend API at {API_BASE_URL}: {exc}")
        return None


# ── Sidebar navigation ────────────────────────────────────────────────────────

st.sidebar.title("Pharmacy Expiry Rescue")
owner_api_key = st.sidebar.text_input(
    "Owner API Key (optional in dev)",
    type="password",
    help="Required for approving/rejecting/exporting claims and editing distributor policies when OWNER_API_KEY is set on the server.",
)
page = st.sidebar.radio(
    "Workflow",
    [
        "1. Upload Bill",
        "2. Review & Confirm Stock",
        "3. Near-Expiry & Draft Claim",
        "4. Approve & Export Claim",
        "5. Distributors & Audit",
    ],
)

# ── Page 1: Upload Bill ───────────────────────────────────────────────────────

if page == "1. Upload Bill":
    st.title("Upload Distributor Bill")
    st.caption("Upload a distributor PDF or photo. AI assists with reading; you review everything before any return claim.")

    dist_resp = _api_request("GET", "/distributors")
    dist_names = [d["name"] for d in dist_resp.json()] if dist_resp and dist_resp.status_code == 200 else []
    dist_options = dist_names + ["Other / Unknown"]

    col1, col2 = st.columns(2)
    with col1:
        selected_dist = st.selectbox("Distributor", dist_options)
        if selected_dist == "Other / Unknown":
            distributor = st.text_input("Enter distributor name", value="Unknown")
        else:
            distributor = selected_dist
    with col2:
        invoice_number = st.text_input("Invoice Number (optional)")
        bill_date = st.text_input("Bill Date YYYY-MM-DD (optional)")

    uploaded = st.file_uploader("Choose a PDF, JPG, or PNG bill", type=["pdf", "jpg", "jpeg", "png"])
    if uploaded and st.button("Upload & Extract", type="primary"):
        files = {"file": (uploaded.name, uploaded.getvalue(), uploaded.type or "application/octet-stream")}
        data = {"distributor": distributor}
        if invoice_number.strip():
            data["invoice_number"] = invoice_number.strip()
        if bill_date.strip():
            data["bill_date"] = bill_date.strip()

        with st.spinner("Extracting bill lines..."):
            resp = _api_request("POST", "/bills/upload", files=files, data=data)

        if resp is not None:
            if resp.status_code in (200, 201):
                body = resp.json()
                if body.get("duplicate"):
                    st.warning(f"Duplicate detected — showing existing bill `{body['bill_id']}`.")
                elif body.get("needs_review"):
                    st.warning(f"Bill `{body['bill_id']}` saved and flagged for review: {body['message']}")
                else:
                    st.success(f"Bill `{body['bill_id']}` extracted ({body['lines_extracted']} lines). Next: review lines and confirm physical shelf stock.")
            else:
                st.error(f"Upload failed (HTTP {resp.status_code}): {resp.text}")

# ── Page 2: Review & Confirm Stock ────────────────────────────────────────────

elif page == "2. Review & Confirm Stock":
    st.title("Review Extracted Lines & Confirm Shelf Stock")
    st.caption("Fix any extraction mistakes and enter the actual remaining quantity on your shelf (never assume invoice qty equals shelf stock).")

    bills_resp = _api_request("GET", "/bills")
    bills = bills_resp.json() if bills_resp and bills_resp.status_code == 200 else []
    if not bills:
        st.info("No bills uploaded yet. Go to **1. Upload Bill** first.")
    else:
        labels = {
            f"{b['bill_id']} — {b['distributor']} ({b['status']}{' ⚠️' if b['needs_review'] else ''})": b
            for b in bills
        }
        chosen_label = st.selectbox("Select bill", list(labels.keys()))
        bill = labels[chosen_label]

        if not bill["lines"]:
            st.warning("No lines extracted for this bill. It requires manual checking.")
        else:
            for ln in bill["lines"]:
                flag_badge = f" ⚠️ {ln['flag_reason']}" if ln["flagged"] else " ✅ OK"
                with st.expander(f"Line {ln['line_no']}: {ln['medicine']} | Exp: {ln['expiry'] or ln['expiry_raw']}{flag_badge}", expanded=ln["flagged"]):
                    with st.form(f"line_form_{bill['bill_id']}_{ln['line_no']}"):
                        c1, c2, c3 = st.columns(3)
                        med = c1.text_input("Medicine", value=ln["medicine"] or "")
                        batch = c2.text_input("Batch", value=ln["batch"] or "")
                        exp_raw = c3.text_input("Expiry (as printed)", value=ln["expiry_raw"] or "")

                        c4, c5, c6 = st.columns(3)
                        qty = c4.number_input("Invoice Qty", min_value=1, value=int(ln["quantity"] or 1))
                        rate = c5.number_input("Rate (Rs)", min_value=0.01, value=float(ln["rate"] or 1.0), format="%.2f")
                        shelf = c6.number_input(
                            "Actual Remaining Shelf Qty",
                            min_value=0,
                            value=int(ln["shelf_qty"]) if ln["shelf_qty"] is not None else 0,
                        )
                        submitted = st.form_submit_button("Save Corrections & Confirm Stock")
                        if submitted:
                            payload = {
                                "medicine": med,
                                "batch": batch,
                                "expiry_raw": exp_raw,
                                "quantity": int(qty),
                                "rate": float(rate),
                                "shelf_qty": int(shelf),
                            }
                            patch_resp = _api_request("PATCH", f"/bills/{bill['bill_id']}/lines/{ln['line_no']}", json=payload)
                            if patch_resp and patch_resp.status_code == 200:
                                st.success("Saved and re-validated.")
                            elif patch_resp:
                                st.error(f"Update failed: {patch_resp.text}")

# ── Page 3: Near-Expiry & Draft Claim ─────────────────────────────────────────

elif page == "3. Near-Expiry & Draft Claim":
    st.title("Near-Expiry Stock & Draft Return Claim")
    resp = _api_request("GET", "/expiry/near")
    data = resp.json() if resp and resp.status_code == 200 else {"count": 0, "items": []}
    items = data.get("items", [])

    if not items:
        st.info("No near-expiry items currently inside distributor return windows.")
    else:
        st.write(f"Found **{len(items)}** eligible item(s).")
        by_dist: dict[str, list[dict]] = {}
        for item in items:
            by_dist.setdefault(item["distributor"], []).append(item)

        for dist, d_items in by_dist.items():
            st.subheader(dist)
            selected_ids = []
            for it in d_items:
                confirmed = "✅" if it["shelf_qty_confirmed"] else "⏳ Confirm shelf qty first"
                label = (
                    f"{it['medicine']} | Batch: {it['batch'] or 'N/A'} | Exp: {it['expiry']} "
                    f"({it['days_to_expiry']}d left) | Shelf Qty: {it['shelf_qty']} | {confirmed}"
                )
                if st.checkbox(label, key=f"chk_{it['bill_line_id']}", disabled=not it["shelf_qty_confirmed"]):
                    selected_ids.append(it["bill_line_id"])

            if selected_ids and st.button(f"Create Draft Claim for {dist}", key=f"draft_{dist}"):
                c_resp = _api_request(
                    "POST",
                    "/claims/draft",
                    json={"distributor": dist, "bill_line_ids": selected_ids, "use_ai": True},
                )
                if c_resp and c_resp.status_code == 201:
                    st.success(f"Draft claim #{c_resp.json()['id']} created. Go to **4. Approve & Export Claim** to review.")
                elif c_resp:
                    st.error(f"Could not create draft: {c_resp.text}")

# ── Page 4: Approve & Export Claim ────────────────────────────────────────────

elif page == "4. Approve & Export Claim":
    st.title("Approve or Reject Return Claims")
    st.info("Nothing is ever exported or sent until you click **Approve**. AI cannot approve or send claims.")

    resp = _api_request("GET", "/claims")
    claims = resp.json() if resp and resp.status_code == 200 else []
    if not claims:
        st.warning("No claims found.")
    else:
        for claim in claims:
            with st.expander(
                f"Claim #{claim['id']} — {claim['distributor']} | {claim['status'].upper()} | "
                f"{claim['total_items']} item(s) | Rs {claim['total_value']:.2f}",
                expanded=claim["status"] in ("draft", "approved"),
            ):
                st.text_area("Draft Letter", value=claim.get("draft_text") or "", height=220, disabled=True, key=f"txt_{claim['id']}")
                col1, col2, col3 = st.columns(3)
                if claim["status"] == "draft":
                    if col1.button("Approve Claim", key=f"app_{claim['id']}", type="primary"):
                        r = _api_request("POST", f"/claims/{claim['id']}/approve", owner_key=owner_api_key)
                        if r and r.status_code == 200:
                            st.success("Claim approved.")
                        elif r:
                            st.error(r.text)
                    reason = col2.text_input("Rejection reason", key=f"rsn_{claim['id']}")
                    if col2.button("Reject Claim", key=f"rej_{claim['id']}"):
                        r = _api_request("POST", f"/claims/{claim['id']}/reject", owner_key=owner_api_key, json={"reason": reason})
                        if r and r.status_code == 200:
                            st.warning("Claim rejected.")
                        elif r:
                            st.error(r.text)
                elif claim["status"] == "approved":
                    if col3.button("Export to Google Sheets", key=f"exp_{claim['id']}", type="primary"):
                        r = _api_request("POST", f"/claims/{claim['id']}/export", owner_key=owner_api_key)
                        if r and r.status_code == 200:
                            st.success(r.json().get("message", "Exported."))
                        elif r:
                            st.error(r.text)
                elif claim["status"] == "sent":
                    st.success(f"Exported ({claim.get('export_ref') or 'completed'}).")

# ── Page 5: Distributors & Audit ──────────────────────────────────────────────

elif page == "5. Distributors & Audit":
    st.title("Distributor Return Windows & Audit History")

    d_resp = _api_request("GET", "/distributors")
    if d_resp and d_resp.status_code == 200:
        st.dataframe(d_resp.json(), use_container_width=True)

    with st.form("dist_form"):
        name = st.text_input("Distributor Name")
        days = st.number_input("Return Window (days before expiry)", min_value=1, max_value=365, value=30)
        if st.form_submit_button("Save Policy"):
            r = _api_request(
                "PUT",
                "/distributors",
                owner_key=owner_api_key,
                json={"name": name, "return_window_days": int(days)},
            )
            if r and r.status_code == 200:
                st.success("Policy saved.")
            elif r:
                st.error(r.text)

    st.subheader("Recent Audit Log")
    a_resp = _api_request("GET", "/audit?limit=50")
    if a_resp and a_resp.status_code == 200:
        st.dataframe(a_resp.json(), use_container_width=True)
