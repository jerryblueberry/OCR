# Citizen residency pack (P0)

One folder per required cert row from the onboarding UI (Citizen flow).

Suggested layout per type:

```text
first_aid/
  sample_digital.json + .expected.json   # already linked from ../../first_aid_certificate
wwcc_nsw/
police_check/
drivers_licence/
ndis_worker_screening/
education/
identity_passport/
vehicle_insurance/
```

`expected.json` for host-mode eval should include:

```json
{
  "expected_document_type": "first_aid_certificate",
  "target_fields": ["number", "dateOfCompletion", "issuedDate", "expiryDate", "issuer"],
  "fields": {
    "number": "...",
    "issuer": "...",
    "dateOfCompletion": "15/04/2026",
    "issuedDate": "15/04/2026",
    "expiryDate": null
  }
}
```

Until dedicated pack samples exist, unit tests cover host projection against existing type fixtures.
