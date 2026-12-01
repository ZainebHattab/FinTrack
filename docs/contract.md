# FinTrack: contract for Days 2-3 (users app)

Owner of this file: Zaineb (back-end). Consumer: Chaima (templates).
If you want to change a name below, say it in a PR and update this file in the same PR.

## General rules

- **No URL namespaces.** Use bare names: `{% url 'login' %}`, never `{% url 'users:login' %}`.
- All user pages live under the prefix `/users/`.
- Every template starts with `{% extends 'base.html' %}` and fills these blocks (to be defined in `base.html`): `{% block title %}` and `{% block content %}`.
- `base.html` must display Django messages (`{% if messages %}` ... `{% for message in messages %}` ... `message.message`, `message.tags`) and use `user.is_authenticated` for the navbar. `user` is available in every template with no work from the view.
- Every form template needs `{% csrf_token %}` inside `<form method="post">`.
- Forms already put the Bootstrap class `form-control` on their inputs, so `{{ field }}` renders styled. You handle the label, the layout and the errors.
- Error display: `{{ form.non_field_errors }}` for global errors, `{{ field.errors }}` for each field.
- **Logout must be a POST** (Django 5+ refuses GET). Use a small form with `{% csrf_token %}` and a button, not a link.

## Pages

| Page | URL name | Path | Template | Needs login |
|---|---|---|---|---|
| Register | `register` | `/users/register/` | `templates/users/register.html` | No |
| Login | `login` | `/users/login/` | `templates/users/login.html` | No |
| Logout | `logout` | `/users/logout/` (POST) | none (redirects to `login`) | Yes |
| Password reset: ask for email | `password_reset` | `/users/password-reset/` | `templates/users/password_reset_form.html` | No |
| Password reset: email sent | `password_reset_done` | `/users/password-reset/done/` | `templates/users/password_reset_done.html` | No |
| Password reset: set new password | `password_reset_confirm` | `/users/reset/<uidb64>/<token>/` | `templates/users/password_reset_confirm.html` | No |
| Password reset: finished | `password_reset_complete` | `/users/reset/done/` | `templates/users/password_reset_complete.html` | No |
| Profile | `profile` | `/users/profile/` | `templates/users/profile.html` | Yes |

Extra templates for the reset email (plain text, no `extends`):
- `templates/users/password_reset_email.html` (body)
- `templates/users/password_reset_subject.txt` (one line, no line break)

Redirects (already in `settings.py`): after login go to `profile`, after logout go to `login`. Protected pages redirect anonymous users to `login`.

## Forms and context

### Register
- Context: `form`
- Fields: `username`, `email`, `password1`, `password2`
- On success: redirect to `login` with a success message.

### Login
- Context: `form`, `next`
- Fields: `username`, `password`
- Put `<input type="hidden" name="next" value="{{ next }}">` inside the form.
- Add links to `register` and `password_reset`.

### Logout
- No template. Nav item: `<form method="post" action="{% url 'logout' %}">{% csrf_token %}<button type="submit">Log out</button></form>`.

### Password reset: ask for email
- Context: `form`
- Fields: `email`
- On success: redirect to `password_reset_done`.

### Password reset: email sent
- Context: none (static text: "If an account exists for this email, we sent a reset link.").

### Password reset: set new password
- Context: `form`, `validlink` (boolean)
- Fields: `new_password1`, `new_password2`
- If `validlink` is true, show the form. If false, show "This link is invalid or already used" with a link to `password_reset`.
- On success: redirect to `password_reset_complete`.

### Password reset: finished
- Context: none. Show a message and a link to `login`.

### Password reset email (`password_reset_email.html`)
- Context: `protocol`, `domain`, `uid`, `token`, `user`
- Reset link: `{{ protocol }}://{{ domain }}{% url 'password_reset_confirm' uidb64=uid token=token %}`
- In dev the email is printed in the terminal running `runserver`.

### Profile
- Context: `form` (the user's own data); `user` is also available.
- One form, one POST, one submit button. It edits the user and their profile together.
- Fields:

| Field | Type | Required | Widget | Notes |
|---|---|---|---|---|
| `first_name` | text | no | text input | |
| `last_name` | text | no | text input | |
| `email` | email | yes | email input | must be unique |
| `currency` | choice | yes | select | `TND` (default), `EUR`, `USD` |
| `monthly_income` | decimal | no | number input | 2 decimals, must be >= 0, can be empty |

- `username` is displayed with `{{ user.username }}` and is **not editable**.
- Render each field with `{{ form.field_name }}`. The select gets `form-select` instead of `form-control`, so don't add classes yourself.
- On success: redirect back to `profile` with the success message "Profile updated."
## Messages

Success messages use the `success` level (Bootstrap class `alert-success`). Errors use `error` (map `message.tags` `error` to `alert-danger` in `base.html`).

## What you can rely on

- The names in this file will not change without a PR.
- Until my views are merged, your templates can be tested by pointing a temporary view at them, but don't commit that view.
