## Summary

<!-- Describe the change and link the relevant issue. -->

## Acceptance criteria

- [ ] `GET /api/items?q=<term>` returns items whose names contain the term.
- [ ] Matching is partial and case-insensitive for ASCII names.
- [ ] Omitted, empty, or whitespace-only `q` returns the full item list.
- [ ] No match returns `200 OK` with an empty array.

## Tests

- [ ] A substring in the middle of a name returns matching items.
- [ ] Multiple names containing the search term are returned.
- [ ] No match returns an empty list.
- [ ] Empty and whitespace-only queries remain unfiltered.

## Verification

- [ ] Backend tests and lint pass.
- [ ] Required CI checks pass.
