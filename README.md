# RealRate

Platform for honest ratings and reviews — backend API (Django + DRF).

## Status

In development. Ready: Django + DRF skeleton, PostgreSQL, Docker for local development,
custom User model (login by email, case-insensitive), user roles (user / admin),
auth API: registration with email verification, login, refresh, logout,
password reset ("forgot password"); profile with photo and password change;
list of cities; establishments with photos (added in the admin panel, public
list with filters and pages, details); reviews and ratings of establishments.

## Tech stack

- Python 3.13, Django 6.1, Django REST Framework
- PostgreSQL 17
- Poetry, Docker Compose
- djangorestframework-simplejwt (JWT authentication)
- Argon2 (password hashing)
- WhiteNoise (static files)
- Celery + Redis (background jobs: sending emails)
- django-axes (limit of failed logins to the admin panel)
- drf-spectacular (Swagger API docs)
- pytest + pytest-django (tests)
- Black (formatter), Ruff (linter)

## Run with Docker

1. Copy `.env.example` to `.env` and fill in the values
   (generate `DJANGO_SECRET_KEY` with the command from the file).
2. Start:

   ```
   docker compose up -d --build
   ```

   Database migrations are applied automatically on start.

3. Create an admin account (asks for email and password):

   ```
   docker compose exec web python manage.py createsuperuser
   ```

4. Open http://localhost:8000/api/docs/ (Swagger) or http://localhost:8000/admin/

Useful commands:

```
docker compose logs -f web      # Django logs
docker compose logs -f worker   # background jobs (emails) logs
docker compose down             # stop (data is kept)
docker compose down -v          # stop and DELETE database and uploaded files
```

Code changes are picked up automatically by `web`. The `worker` does NOT
reload: after changing code it runs, use `docker compose restart worker`.
After pulling new migrations: `docker compose exec web python manage.py migrate`.
After changing dependencies, rebuild: `docker compose up -d --build`.

## Run without Docker (IDE)

The database and Redis still run in Docker:

```
docker compose up -d db redis
poetry install
```

Emails are sent only while a worker runs: `docker compose up -d worker`
(it uses the same Redis as Django from the IDE).

Django does not read `.env` by itself — load it in your IDE
(PyCharm: Run Configuration → Paths to ".env" files).

Migrations are not applied automatically here. After pulling new code, run
`manage.py migrate` from your IDE (same Run Configuration with `.env`).

## Access

- Every endpoint requires a logged-in user (`Authorization: Bearer <access>`),
  otherwise `401`.
- Open to everyone: registration, email verification (and sending the email
  again), login, refresh, logout, password reset, the list of cities,
  establishments (list and details), reading reviews and API docs
  (`/api/docs/`, `/api/schema/`).
- Browser pages may call the API only from allowed frontend addresses (CORS):
  by default the local frontend dev server `http://localhost:5173` and
  `http://127.0.0.1:5173`; others are set in `DJANGO_CORS_ALLOWED_ORIGINS`.
- Over HTTPS the Django admin login works only from site addresses listed in
  `DJANGO_CSRF_TRUSTED_ORIGINS`, otherwise `403`.
- Links built by the server start with `https://` only when
  `DJANGO_SECURE_PROXY_SSL_HEADER=True` (Nginx must set `X-Forwarded-Proto`).

## Errors

Every error has the same format. `code` never changes, check it in code;
`message` is text for people and may change.

`message` is always in Ukrainian, whatever language the browser asks for.

```
{"code": "invalid_credentials", "message": "Неправильний email або пароль"}
```

Field errors (`400`) list all fields at once:

```
{"code": "validation_error", "message": "Некоректні дані",
 "fields": {"email": [{"code": "email_taken", "message": "Цей email уже зареєстровано"}]}}
```

Field codes:

| Code | When |
|---|---|
| `required` | field is missing, empty or `null` |
| `invalid` | wrong format (email, first or last name; `city` filter or a review score is not a whole number) |
| `invalid_choice` | unknown establishment type in the `type` filter |
| `max_length` | email longer than 254 characters, review text longer than 2000 |
| `min_value` / `max_value` | review score is less than 1 / more than 5 |
| `email_taken` | email is already registered |
| `password_invalid` | password breaks the rules (length, letters, digits, special characters, spaces) |
| `password_too_common` | password is too common |
| `password_too_similar` | password is too similar to the email or name |
| `passwords_do_not_match` | `password_confirm` differs from `password` |
| `invalid_current_password` | current password is wrong (change password) |
| `password_same_as_current` | new password is the same as the current one (change password) |

Other codes:

| Code | Status | When |
|---|---|---|
| `invalid_credentials` | 401 | wrong email or password, or deactivated account (login) |
| `invalid_refresh_token` | 401 | refresh token expired, already used or logged out |
| `email_not_verified` | 403 | right email and password, but the email is not confirmed yet (login) |
| `invalid_link` | 400 | link from the email is invalid, expired or already used (email verification, password reset) |
| `throttled` | 429 | too many login attempts, requests to send an email (verification again, password reset), password changes, photo uploads and removals or new reviews |
| `parse_error` | 400 | request body is not valid JSON |
| `method_not_allowed` | 405 | wrong HTTP method |
| `unsupported_media_type` | 415 | request body is not JSON or a form (e.g. `text/plain`) |
| `not_acceptable` | 406 | client asks for a response format other than JSON |
| `not_authenticated` | 401 | no access token (with `/me` and other protected endpoints) |
| `token_not_valid` | 401 | access token broken or expired (with `/me` and other protected endpoints) |
| `user_inactive` / `user_not_found` | 401 | access token of a deactivated / deleted user (with `/me` and other protected endpoints) |
| `permission_denied` | 403 | not allowed for this user (changing or deleting someone else's review) |
| `not_found` | 404 | establishment or review does not exist or its city is switched off; page number out of range (lists of establishments and reviews) |

Server errors (`500`) and unknown URLs (`404`) are not in this format.

## Users

- Login by **email + password**, there is no username.
- Email is case-insensitive: `Ivan@Mail.com` and `ivan@mail.com` are the same
  account. Emails are stored in lowercase.
- One account per email (duplicates are rejected, also by the database).
- Email must have a real domain: `x@localhost` and `x@[127.0.0.1]` are rejected.
- Password: 8–64 characters, at least 1 uppercase letter, 1 digit and
  1 special character; only Latin letters, digits and special characters,
  no spaces. It also must not be too common or too similar to the email/name.
  "Too common" is checked against Django's list of ~20 000 passwords, also
  with special characters removed (`Password123!` is common: `password123`).
  Passwords are stored hashed (Argon2). These rules apply everywhere,
  including the admin panel and `createsuperuser`.
- Every user has a role: `user` (default) or `admin`.
- Access to the admin panel (`/admin/`) depends only on the role: `admin` has
  full access, `user` has none.
- `createsuperuser` always creates a user with role `admin`.
- After 5 failed logins to the admin panel from one IP, logging in there from
  that IP is closed for 15 minutes (`429`), even with the right password.
  Failures with different emails count together; a successful login resets
  the count.
- This limit and the API login limit are separate: failures in one don't
  count in the other.
- Another admin can unlock an IP earlier: delete its records in the admin
  panel, `Axes` → access attempts.
- An admin can change other users' role and active status in the admin panel,
  but not their own (so nobody locks themselves out).

### Registration

- Fields: `email`, `first_name`, `password`, `password_confirm` are required;
  `last_name` is optional (stored as empty).
- First and last name: 2–20 characters, start and end with a letter; only
  Ukrainian or Latin letters, hyphen and apostrophes (`'` `’` `ʼ`); no spaces
  or digits.
  Letters `Ё Ъ Ы Э` are not accepted.
- Registration does NOT log the user in: the answer is `201` with a message
  only (no tokens), and an email with a confirmation link is sent.
- A new user always gets role `user`; `role`, `is_staff`, `email_verified`
  and other extra fields in the request are ignored.
- Errors are returned per field, all at once (see [Errors](#errors)).

### Email verification

- The email has a link to the frontend page
  `<FRONTEND_URL>/verify-email?uid=...&token=...`. The page sends `uid` and
  `token` to the API.
- Success: the email is confirmed and the user is logged in at once: the
  answer is the user and a token pair, like login (access lives 15 minutes,
  refresh 3 days). This is the first login (`last_login` is set).
- The link works once and for 24 hours. Expired, already used, changed,
  or of a deactivated account: always `400`, code `invalid_link`.
- Two clicks at the same moment: only one logs in, the other gets
  `invalid_link`.
- Sending the email again: send the email address. The answer is always the
  same `200` message, registered or not (nobody can find out who is
  registered). The email is sent only to an active account whose email is
  not confirmed yet. At most 5 requests per hour from one IP, then `429`.
- Older links keep working after a new email is sent, until the first one
  is used.
- Users created by `createsuperuser` and users that existed before email
  verification count as confirmed. In the admin panel it is the
  `email verified` checkbox.

### Password reset ("forgot password")

- Request: send the email address. The answer is always the same `200`
  message, registered or not. The email is sent only to an active account
  (also when its email is not confirmed yet). At most 5 requests per hour
  from one IP, then `429` (counted separately from "send the verification
  email again").
- The email has a link to the frontend page
  `<FRONTEND_URL>/reset-password?uid=...&token=...`. The page sends `uid`,
  `token`, `password` and `password_confirm` to the API.
- The new password follows the same rules as in registration; errors are
  per field. Password errors are reported before a bad link.
- Success: `204`, no tokens: the user logs in with the new password. All
  sessions of the user end (refresh tokens stop working; access tokens still
  work until they expire, max 15 minutes). The email counts as confirmed.
- The link works once and for 1 hour. It also stops working when the user
  logs in after it was sent (remembered the password). Expired, already used,
  changed, or of a deactivated account: always `400`, code `invalid_link`.
- Two submits at the same moment: only one changes the password, the other
  gets `invalid_link`.
- A refresh token that stopped working because of a password reset is not
  treated as theft: sending it gets `401`, new sessions stay.

### Login, refresh and logout

- Login: email (any case) + password. The response is the same as for
  email verification: the user and a token pair. `last_login` is updated.
- A wrong password, an unknown email and a deactivated account all get the
  same error: `401`, code `invalid_credentials`.
- Right password but the email is not confirmed: `403`, code
  `email_not_verified` (a wrong password still gets `invalid_credentials`).
- `DJANGO_EMAIL_VERIFICATION_REQUIRED=False` turns this check off for login
  and refresh (until the server can send emails). Registration still sends
  the email and gives no tokens.
- At most 10 login attempts per minute from one IP; then `429`, even with
  the right password.
- Refresh: send the refresh token, get a new pair. A refresh token works
  only once: after it is exchanged, it stops working.
- A refresh token lives 3 days, but refreshing can continue a session for at
  most 14 days after the login. Then refresh answers `401`, code
  `invalid_refresh_token`, and the user logs in with the password again. Every
  login (also email verification and password change) starts new 14 days;
  each device has its own.
- Sending an already exchanged refresh token again is treated as theft:
  all sessions of that user are ended, the user has to log in again.
  Two refreshes with the same token at the same moment (e.g. two browser
  tabs) count as this too, so only one refresh may run at a time.
- Logout: send the refresh token, it stops working; other devices stay
  logged in. Logging out again with the same token is not an error (`204`).
- Logging out with an already exchanged refresh token is treated as theft too:
  all sessions of that user are ended, the answer is still `204`. So the
  frontend must not log out while a refresh is running: it waits for the new
  refresh token and sends that one.
- The access token can't be revoked: after logout it still works until it
  expires (max 15 minutes), so the frontend must delete both tokens.
- If the refresh token can't be used (expired, already used, logged out,
  password reset or change, account deactivated, email not confirmed), the answer is always
  `401`, code `invalid_refresh_token`: the user has to log
  in again.

### Profile

- Only for a logged-in user (access token). Without a token: `401`,
  code `not_authenticated`; a deactivated user gets `401`, code
  `user_inactive`, at once (not only when the token expires).
- View: the same user block as in the login response.
- The user block has `photo`: a full URL of the profile photo, or `null`
  when there is none (the photo is optional).
- Change: only the first and last name. Send one or both; a field that is
  not sent stays as it is. Same rules as in registration; an empty
  `last_name` clears it. The answer is the updated user block.
- Email, role and other fields in the request are ignored: they can't be
  changed here.
- If any field is wrong, nothing is saved; all errors come at once.
- Changing the name doesn't undo a change the admin makes at the same moment
  (e.g. deactivating the account).

### Profile photo

- Only for a logged-in user (access token), like the profile.
- Upload or replace: `multipart/form-data` with the file in `photo` (JSON is
  not accepted: `415`). The answer is the updated user block.
- Only JPEG, PNG or WebP, recognized by the content, not by the file name;
  anything else (or a broken file): `400`, code `invalid_image`.
- At most 5 MB: otherwise `400`, code `photo_too_large`.
- No file: `400`, code `required`.
- The photo is saved shrunk to fit 512×512 (proportions kept, a smaller one
  is not enlarged), turned the right way up, as JPEG; a transparent
  background becomes white. EXIF (camera data, GPS location) is not kept.
- Where photos are kept: with `AWS_STORAGE_BUCKET_NAME` set, in that S3
  bucket (the URL points straight to the bucket); without it, on disk in
  `media/` (locally).
- A new photo gets a new URL; the old file is deleted. If deleting the old
  file fails, the new photo is still saved and the answer is `200`.
- Remove: the answer is the user block with `photo: null`; removing when
  there is no photo is not an error.
- At most 20 uploads and removals per hour per user; then `429`.
- An admin can only see and remove a user's photo in the admin panel, not
  upload one. Deleting a user deletes their photo file too.

### Change password

- Only for a logged-in user. Send `current_password`, `password` and
  `password_confirm`.
- The new password follows the same rules as in registration and must differ
  from the current one. A wrong current password is a field error (`400`,
  code `invalid_current_password`), not `401`: the user stays logged in.
  All field errors come at once.
- Success: `200` with a new token pair. This device stays logged in and must
  store the new pair; other devices are logged out (their refresh tokens
  stop working; access tokens still work until they expire, max 15 minutes).
- A refresh token that stopped working because of a password change is not
  treated as theft: sending it gets `401`, new sessions stay.
- After the change the user gets an email "your password was changed" with a
  link to the frontend page `<FRONTEND_URL>/forgot-password`: if it wasn't
  them, they reset the password there (that logs out all devices). The link
  has no token, so it doesn't expire. A failed change sends no email.
- Two submits at the same moment: only one changes the password, the other
  gets `invalid_current_password`.
- At most 10 requests per hour per user, then `429`.

API endpoints are documented in Swagger: http://localhost:8000/api/docs/

## Places

### Cities

- The list of cities is public. An expired or broken token sent with the
  request is ignored, not answered with `401`.
- The list has all cities, sorted by name and without pages. Inactive ones
  are there too, with `is_active: false`.
- The cities (24 regional centres of Ukraine and Сімферополь) are added by
  a data migration, all active. A new city = a new data migration.
- An admin can only switch a city on or off in the admin panel: not add,
  rename or delete it. The API can't change cities at all.

### Establishments

- Establishments are added, changed and deleted only in the admin panel; the
  API only reads them.
- Required: name, type, city, address. Optional: description, phone, website.
- Types: `restaurant_cafe`, `medical_facility`, `veterinary_clinic`,
  `auto_service`, `beauty_salon`, `hotel`. The API gives only the code; the
  admin panel shows the Ukrainian name.
- Only an active city can be chosen for a new establishment or when its city
  is changed. An establishment of a city switched off later stays editable.
- The same name, city and address together can't be used twice.
- A city that has establishments can't be deleted.
- The list and the details are public. An expired or broken token sent with
  the request is ignored, not answered with `401`.
- Establishments of a switched-off city are hidden: not in the list, details
  answer `404`. When the city is switched on again, they are back.
- The list is sorted by name and comes in pages of 20:
  `{"count", "next", "previous", "results"}`, page number in `?page=`.
  A page that doesn't exist: `404`, code `not_found`.
- Filters: `?city=<city id>` and `?type=<type code>`, together they mean
  both. An empty value means no filter. An unknown or switched-off city
  gives an empty list. A `city` that is not a whole number or an unknown
  `type`: `400` on that field. `next` and `previous` keep the filters.
- Details by establishment id; an unknown id: `404`, code `not_found`.
- Each establishment has its city (`id`, `name`, `is_active`) and `photos`:
  a list of `{"id", "image"}`, where `image` is a full URL, in the order
  they were added; an empty list when there are none.
- `rating` is the average `overall_rating` of its reviews, rounded to one
  decimal (4.25 → 4.3), `null` when there are no reviews; `reviews_count` is
  their number. Both are in the list and in the details.

### Establishment photos

- Added and deleted only in the admin panel, on the establishment page.
  Optional, at most 3 per establishment: a 4th is an error in the form, also
  when the request is sent without the page.
- Only JPEG, PNG or WebP, at most 5 MB, otherwise an error in the form and
  nothing is saved.
- Saved like profile photos, but shrunk to fit 1280×1280: proportions kept,
  a smaller one is not enlarged, JPEG, EXIF (camera data, GPS location) is
  not kept. Kept in the same place as profile photos (S3 or `media/`).
- A saved photo can't be replaced: to change it, delete it and add a new one.
- Deleting a photo or the whole establishment deletes the files too.
- One admin form with 3 photos can be up to 15 MB: the web server in front
  of Django must accept requests that big.

### Reviews

- Reading is public. An expired or broken token sent with the request is
  ignored, not answered with `401`.
- The reviews of an establishment come newest first, in pages of 20, in the
  same format as the list of establishments.
- Each review has its author (`id`, `first_name`, `last_name`, `photo`; never
  the email), five scores, `description`, `created_at` and `updated_at`.
- Scores: `service_quality`, `customer_service`, `value_for_money`, `comfort`,
  `overall_rating`. All are required, whole numbers from 1 to 5.
  `overall_rating` is set by the user, not calculated from the other four.
- `description` is optional, at most 2000 characters.
- Only a logged-in user can add a review, otherwise `401`. A user can add
  several reviews of the same establishment.
- The author is always the logged-in user; an author or establishment sent in
  the request is ignored.
- At most 5 requests to add a review per hour per user, then `429`. Requests
  with errors count too; reading, changing and deleting are not limited.
- Only the author can change or delete a review: others get `403`, code
  `permission_denied` (admins too), a guest gets `401`.
- Change: send only the fields to change, the others stay as they are. The
  answer is the updated review. The author and the establishment can't be
  changed.
- Two changes of different fields at the same moment are both saved. A review
  deleted at the same moment stays deleted.
- Delete: `204`.
- Reviews of establishments of a switched-off city are hidden: reading,
  adding, changing and deleting answer `404`. When the city is switched on
  again, they are back.
- My reviews: a logged-in user sees only their own ones, newest first, in pages
  of 20. Each has its establishment (`id`, `name`, `city`, `address`) instead of
  the author. Those of a switched-off city are not in the list.
- An admin can only see and delete reviews in the admin panel, not add or
  change them.
- Deleting a user or an establishment deletes their reviews too.

## Emails

- Emails are sent in the background by the `worker`, the API answer doesn't
  wait for the mail server.
- Without `EMAIL_HOST` in `.env` nothing is sent: the email (with its links)
  is printed as plain text to `docker compose logs worker`. Locally that's
  the way to open links from emails.
- With `EMAIL_HOST` set, emails go through that SMTP server (settings in
  `.env.example`).
- If the mail server fails, sending is retried 5 times over about 5 minutes,
  then the error is in the worker logs.
- Emails are sent by registration, by "send the email again"
  (email verification), by password reset and by password change. The email
  may arrive a few seconds later.
- Manual check from `docker compose exec web python manage.py shell`:
  `send_email.delay("Subject", "Text", "a@mail.com")` (from `users.tasks`;
  the address is one string, not a list).

## Tests

```
docker compose exec web pytest
```

Tests use a separate database (`test_<POSTGRES_DB>`), created and deleted automatically.

## Code quality

```
poetry run black .
poetry run ruff check .
```

## Translations

Texts in code are English, wrapped in `_()`; Ukrainian translations are in
`locale/uk/LC_MESSAGES/django.po`. After adding or changing a text:

```
docker compose exec web python manage.py makemessages -l uk --ignore=.venv --ignore=staticfiles --ignore=media
# fill in the empty msgstr "" in django.po, then:
docker compose exec web python manage.py compilemessages --ignore=.venv
```

Commit both `django.po` and `django.mo`. Without `--ignore=.venv` the
commands also go through the installed packages.

`makemessages` may fill a new text with the translation of a similar old one
and mark it `#, fuzzy`. Such translations are not used: write the right one
and delete the `#, fuzzy` line (and the `#|` line under it).
