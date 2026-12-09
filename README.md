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

Deploy `app.py` from this repository. In the app's **Settings → Secrets**, add
the `sheet_url` value and the service-account fields under
`gcp_service_account`:

```toml
sheet_url = "https://docs.google.com/spreadsheets/d/<spreadsheet-id>/edit"

[gcp_service_account]
type = "service_account"
project_id = "<project-id>"
private_key_id = "<private-key-id>"
private_key = "<private-key-from-service-account-json>"
client_email = "<service-account-email>"
client_id = "<client-id>"
token_uri = "https://oauth2.googleapis.com/token"
```

Use the corresponding values from the Google Cloud service-account JSON file,
and share the spreadsheet with `client_email` with edit access. Never commit
`secrets.toml` or the service-account JSON file.