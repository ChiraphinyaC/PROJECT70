# PROJECT70

## Run locally

Install the dependencies and start the Streamlit app:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Without Streamlit secrets, submitted responses are saved to
`survey_responses_backup.csv` locally.

## Deploy on Streamlit Community Cloud

Deploy `app.py` from this repository. Configure the Apps Script web app to
accept a JSON `POST` and write the response row to your spreadsheet. In the
Streamlit app's **Settings → Secrets**, set its deployed HTTPS URL:

```toml
gsheet_webhook_url = "https://script.google.com/macros/s/<deployment-id>/exec"
```

The webhook URL is read from `st.secrets["gsheet_webhook_url"]`; do not commit
it to the repository. Without this secret, responses are still backed up to
`survey_responses_backup.csv` locally.