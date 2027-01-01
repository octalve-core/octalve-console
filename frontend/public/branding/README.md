# Octalve Cloud Console brand asset

Place the user-approved transparent PNG at the exact path:
`frontend/public/branding/octalve-cloud-logo.png`

The Console sidebar renders **only this logo** on a white brand bar, like Octalve Finance.
For a short period before the asset is uploaded it falls back to the existing
Octalve asset at `frontend/public/assets/logo/octalve.png`.
Keep the original PNG's transparent background; preserve aspect ratio.
Do not add separate Octalve Console/Cloud business OS label text.

## Five-screen authentication artwork (28 Oct 2026)

The user-approved scenic illustration in the HTML preview is **one image**.
The approved 273,266-byte WebP was uploaded on 2026-10-28 (commit `dadeaf294eb5ee8a0d7567d819b6785706533106`) at exactly:

`frontend/public/branding/octalve-auth-background.webp`

It is served at `/branding/octalve-auth-background.webp` by Next.js. The
single `features/auth/components/AuthLayout.module.css` owns its background;
never inline a multi-megabyte base64 string or import the untrusted preview's
`<script>` into React. The stylesheet provides a flat gold fallback until
the artwork is uploaded. The asset is integrity-checked by `frontend/scripts/check-auth-scenic-artwork.cjs`. For release acceptance, the deployed file must return
HTTP 200 on the qualified Review deployment, have image MIME type and be
visually verified at 320, 360, 390, 768, 1024 and 1440 px.

The **existing approved** `octalve-cloud-logo.png` remains the sole Cloud
identity asset for dashboard and auth views; the preview's separately embedded
logo is intentionally NOT a new branding authority.

## Sculptural authentication artwork (1 Jan 2027)

The approved Octalve Cloud sculpture, with a transparent cloud opening and background, is delivered as `octalve-auth-sculpture.webp` (960×960, 82,706 bytes). `AuthAppearance.tsx` positions this one decorative asset left of the existing form on desktop and above it on narrow screens. Default dark navy and optional white backgrounds are purely visual, with a dedicated browser-local appearance preference. The original scenic WebP above is retained as a historical asset and is no longer requested by the auth layout. The official brand PNG and all form/session behavior are unchanged. The source signature and browser layout checks qualify the new presentation.
