# Mapping review page

    pip install streamlit
    streamlit run data/review/review_app.py

It opens `data/mapping.db` if that exists. For sample rows, run `python data/review/make_sample_db.py`
and choose "SAMPLE data" in the sidebar.

- `review_app.py`: the page. The dashboard can show it with `from review_app import render; render()`
  after adding `data/review` to `sys.path`.
- `review_store.py`: all database work. It changes only the `verified` flag in `section_mappings`.
  Notes and history go in a separate table, `mapping_reviews`.
- `make_sample_db.py`: writes the labelled sample database.

Names and roles are typed in by the reviewer and not checked. Don't describe a mapping as reviewed by a
lawyer unless a lawyer did it.

To save the history in git, or carry it to another copy of the database:

    python data/review/review_store.py export  data/mapping.db data/review/reviews.json
    python data/review/review_store.py restore data/mapping.db data/review/reviews.json
