import streamlit as st

st.set_page_config(page_title="Reinsurance DQ Platform", layout="wide")

st.title("Reinsurance DQ Platform")
st.caption("Day 0 smoke screen for the future multi-page governance app.")

left, right = st.columns(2)

with left:
    st.subheader("Components")
    st.write("- FastAPI service layer")
    st.write("- DuckDB metastore")
    st.write("- PySpark quality pipeline")
    st.write("- Streamlit governance UI")

with right:
    st.subheader("Day 0 Goal")
    st.info("Get hello world running in every component before building data contracts and DQ logic.")

