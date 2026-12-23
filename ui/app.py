"""
ui/app.py

Streamlit front-end for Pharmacy Expiry Rescue.
Talks to the FastAPI backend over HTTP — no direct database access.

Pages (implemented progressively across project weeks):
  1. Upload Bill      — upload PDF or photo
  2. Review Lines     — see extracted lines, fix validation errors
  3. Near-Expiry List — browse stock flagged for return
  4. Approve Claim    — read draft, then approve or reject (Rule 7)
"""

import streamlit as st

st.set_page_config(page_title="Pharmacy Expiry Rescue", layout="wide")

# ── Sidebar navigation ────────────────────────────────────────────────────────
page = st.sidebar.radio(
    "Navigate",
    ["Upload Bill", "Near-Expiry Stock", "Approve Claim"],
)

# ── Pages ─────────────────────────────────────────────────────────────────────

if page == "Upload Bill":
    st.title("Upload Distributor Bill")
    st.info("Step 2 will implement the extraction pipeline. Coming soon.")
    uploaded = st.file_uploader("Choose a PDF or image", type=["pdf", "jpg", "jpeg", "png"])
    if uploaded:
        st.success(f"File received: {uploaded.name}  ({uploaded.size} bytes)")
        st.warning("Processing not yet wired — backend route is a stub.")

elif page == "Near-Expiry Stock":
    st.title("Near-Expiry Stock")
    st.info("This page will list medicines nearing expiry within the return window.")

elif page == "Approve Claim":
    st.title("Approve Return Claim")
    st.info(
        "Draft claims will appear here for review. "
        "Nothing is sent to the distributor until you click **Approve**."
    )
    # Rule 7: approval gate is here and mandatory.
    st.warning("No pending claims. (Backend stub — implement in Step 4.)")
