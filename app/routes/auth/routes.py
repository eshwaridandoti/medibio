from flask import current_app, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.config.constants import ACCOUNT_STATUS
from app.config.roles import Roles
from app.models.user import DuplicateEmailError, User, ValidationError

from . import auth_bp


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    show_demo = current_app.config.get("SHOW_DEMO_ACCOUNTS", False)
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        user = User.get_by_email(email)

        if not user:
            return render_template("auth/login.html", error="User does not exist", show_demo=show_demo), 401
        if not user.is_active:
            return render_template("auth/login.html", error="Account is deactivated", show_demo=show_demo), 403
        if user.status == ACCOUNT_STATUS[2]:
            return (
                render_template(
                    "auth/login.html",
                    error="Your registration was rejected by civic authority",
                    show_demo=show_demo,
                ),
                403,
            )
        if not user.check_password(password):
            return (
                render_template("auth/login.html", error="Invalid email or password", show_demo=show_demo),
                401,
            )

        login_user(user)
        return redirect(url_for("auth.post_login"))

    return render_template("auth/login.html", show_demo=show_demo)


@auth_bp.route("/post-login")
@login_required
def post_login():
    if current_user.role == Roles.CIVIC:
        return redirect(url_for("civic.dashboard"))

    if current_user.role == Roles.FACILITY:
        return redirect(url_for("facility.dashboard"))

    if current_user.role == Roles.COLLECTOR:
        return redirect(url_for("collector.dashboard"))

    if current_user.role == Roles.DISPOSAL:
        return redirect(url_for("disposal.dashboard"))

    return render_template(
        "auth/login.html",
        error="Your profile is under civic verification",
    )


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        role = request.form.get("role")

        if not email or not password or not role:
            return (
                render_template("auth/register.html", error="All fields are required"),
                400,
            )

        if len(password) < 6:
            return (
                render_template(
                    "auth/register.html",
                    error="Password must be at least 6 characters",
                ),
                400,
            )

        if role not in Roles.PUBLIC_ROLES:
            return (
                render_template("auth/register.html", error="Invalid role selection"),
                400,
            )

        try:
            user = User(email=email, role=role, details={})
            user.set_password(password)
            user.save()

            login_user(user)

            if user.role == Roles.FACILITY:
                return redirect(url_for("facility.profile_setup"))

            if user.role == Roles.COLLECTOR:
                return redirect(url_for("collector.profile_setup"))

            if user.role == Roles.DISPOSAL:
                return redirect(url_for("disposal.profile_setup"))

            return redirect(url_for("auth.login"))

        except DuplicateEmailError:
            return (
                render_template("auth/register.html", error="Email already registered"),
                409,
            )

        except ValidationError as e:
            return render_template("auth/register.html", error=str(e)), 400

        except Exception:
            current_app.logger.exception("Registration failed")
            return (
                render_template(
                    "auth/register.html",
                    error="Registration failed. Please try again.",
                ),
                500,
            )

    return render_template("auth/register.html")


@auth_bp.route("/logout", methods=["GET"])
@login_required
def logout():
    if current_user.is_authenticated:
        logout_user()
    return redirect(url_for("auth.login"))
