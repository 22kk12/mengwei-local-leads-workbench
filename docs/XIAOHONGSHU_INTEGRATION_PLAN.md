# Xiaohongshu Integration Plan

## Current State

`xiaohongshu` is not commercially open in this build.

## What Is Missing

- A real Playwright publisher for Xiaohongshu web
- Scheduler routing and account capability coverage
- Resume / manual-action verification against real DOM state
- Real-account E2E acceptance in launch checklist

## Commercial Launch Gate

Do not expose Xiaohongshu as a live publishing platform until all of these are true:

1. A dedicated publisher module exists and is wired into the scheduler.
2. Account creation / hijack flow is validated against the real Xiaohongshu DOM.
3. Resume flow proves success by checking the page state, not by optimistic status writes.
4. The release smoke check includes Xiaohongshu only as a blocked platform, not as a supported one.

## Recommended Boundary

Keep Xiaohongshu as a planned platform label only, and treat every existing record as legacy data until the full publish chain is implemented and verified.
