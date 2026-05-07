# Ignored Fields Reference

This project supports field-level exclusion so you can suppress expected noise (for example generated IDs) and focus on actionable configuration drift.

## Where it is used

- Frontend panel: **Ignored fields**
- Backend compare input: `POST /api/compare/start`
- Persistent storage: `ignored_paths.json` (or path from `IGNORE_FILE` environment variable)

## Pattern syntax

Patterns are matched against dotted/bracketed paths produced by recursive diffing.

- `*` matches one segment (not crossing dots or list brackets)
- `**` matches any number of segments, including zero
- `[*]` matches any list index

### Examples

- `radiusServers[*].id`
- `radiusAccountingServers[*].id`
- `**.id`
- `TrafficShaping.rules[*].dscpTagValue`

## API behavior

### Start comparison

`POST /api/compare/start`

Body:

```json
{
  "org_id": "123",
  "main_template_id": "N_456",
  "ignored_paths": ["radiusServers[*].id", "**.id"]
}
```

Notes:

- If `ignored_paths` is omitted, the backend automatically loads the persisted list from disk.
- If `ignored_paths` is provided, it must be a JSON array.

### Manage persisted list

- `GET /api/ignored-paths` -> returns `{ "ignored_paths": [...] }`
- `PUT /api/ignored-paths` -> replaces the full list
- `DELETE /api/ignored-paths` -> clears the list

## UI behavior

- Ignored values can appear as `<ignored>` markers in detailed diff tables.
- Summary status includes how many ignore patterns were active for the run.
- Exported JSON includes `ignored_paths` so reports remain auditable.
