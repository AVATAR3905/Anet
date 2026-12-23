# Changelog

## 2.0.1
- Fix wheel metadata.

## 2.0.0
- BREAKING: `parse()` now defaults to `dayfirst=False` (previously `True`) to follow ISO / US conventions. Pass `dayfirst=True` explicitly for dd/mm/yyyy input.
- Drop Python 3.8.

## 1.9.4
- Performance improvements for ISO-8601 parsing.
