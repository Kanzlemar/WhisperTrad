# Issue 01: Clipboard Restore After Paste

Status: resolved
Type: task

## Context
When `delivery_mode == "paste"`, `Delivery.deliver(text, "paste")` writes text to the clipboard and sends `Ctrl+V`. Currently, this permanently destroys the user's previously copied clipboard contents (passwords, code, links, images, text).

## Requirements
- `Delivery` takes optional `get_clipboard` and `restore_delay_s` adapters (defaulting to Win32 read or no-op when empty/unsupported, and configurable).
- When delivering in `"paste"` mode, if prior clipboard text existed, snapshot it before setting the new text.
- After sending `Ctrl+V`, schedule/restore the original clipboard content after a brief delay (e.g. 0.15s) so the target application has time to receive the paste event.
- If getting the clipboard returns None/empty or fails, restore is skipped cleanly without raising.
- Injectable seams for tests so no real clipboard or desktop is touched.

## Acceptance Criteria
- Unit tests verify:
  - When prior clipboard exists, it is restored after Ctrl+V is sent.
  - When restore is disabled or prior clipboard is None, no restore is attempted.
  - Failure to read or restore does not fail the delivery.
