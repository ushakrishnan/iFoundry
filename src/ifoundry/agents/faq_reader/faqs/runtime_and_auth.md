# Runtime and Authentication FAQ

## Which endpoint does the app use?
The endpoint comes from `FOUNDRY_PROJECT_ENDPOINT` in `.env`.

## Which auth modes are supported?
`FOUNDRY_AUTH_MODE` supports `aad` and `key`.

## What model is used?
The model deployment name is read from `AZURE_AI_MODEL_DEPLOYMENT_NAME`.

## What happens if required env vars are missing?
The app fails fast with a clear configuration error.
