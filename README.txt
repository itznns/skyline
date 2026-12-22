RESEARCH ENGINE - VS CODE / WINDOWS

RUN IN VS CODE:
1) Extract this ZIP to a normal folder.
2) Install Python 3.11+ and the VS Code Python extension.
3) Open the extracted folder in VS Code.
4) In the terminal run:  py -3 -m venv .venv
5) Activate it:  .venv\Scripts\activate
6) Install dependencies:  python -m pip install -r requirements.txt
7) Start the website:  python app.py
8) Open http://127.0.0.1:5000

You can also double-click run_windows.bat; it creates the venv and installs packages automatically.

WEBSITE DESIGN:
- Responsive Persian RTL UI, modern cards and mobile layout
- Custom pixel-art moonlit forest background with dark glass overlay (static/moon-forest.webp)
- Source select-all / clear buttons
- Admin design page lets you edit title, subtitle, accent and background colors
- Account/login system and admin page retained

YOUTUBE / APARAT:
- YouTube uses yt-dlp with current web/android/iOS extractor clients. Update it with: python -m pip install -U yt-dlp
- Aparat tries its current and legacy public API, then falls back to indexed public video links via Google News RSS.
- If YouTube or Aparat is blocked on your connection, configure a trusted proxy in the launcher prompt.
- YouTube may require a cookies file for some searches; set YOUTUBE_COOKIES_FILE to a valid exported cookies file if needed.
- Aparat's public search API changes from time to time and may reject automated requests. This is an upstream issue; the app will show the source error rather than crash the whole page.
- CurseForge requires CURSEFORGE_API_KEY environment variable.

SECURITY:
Before public deployment, set a unique ADMIN_PASSWORD and SECRET_KEY environment variable. Default admin credentials in app.py are only for initial local setup; change them before exposing the app publicly. Use HTTPS and COOKIE_SECURE=1 in production.
