import os
from contextlib import contextmanager
from datetime import date, datetime
from functools import wraps

import pymysql
from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
# Sessions and flash() need this. Set SECRET_KEY in your environment for real use.
app.secret_key = os.environ.get("SECRET_KEY", "change-me-before-deploying")


# ---------------------------------------------------------------- database

def get_db():
    return pymysql.connect(
        host=config.DB_HOST,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        database=config.DB_NAME,
        cursorclass=pymysql.cursors.DictCursor,
    )


@contextmanager
def db():
    """Open a connection and always close it, even if a query fails."""
    conn = get_db()
    try:
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------- helpers

def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("customer_id"):
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def clean_int(value, low, high):
    """Return value as an int if it is a whole number between low and high, else None."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


# ---------------------------------------------------------------- pages

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        customer_name = request.form.get("customer_name", "").strip()
        height = clean_int(request.form.get("height"), 50, 272)  # assumed cm
        weight = clean_int(request.form.get("weight"), 20, 500)  # assumed kg
        try:
            dob = datetime.strptime(request.form.get("dob", ""), "%Y-%m-%d").date()
        except ValueError:
            dob = None

        if not username or not email or not customer_name or len(password) < 8:
            flash("Fill in every box. Passwords need at least 8 characters.", "error")
            return render_template("register.html")
        if len(username) > 50 or len(customer_name) > 50 or len(email) > 255:
            flash("Username and name can be 50 characters at most.", "error")
            return render_template("register.html")
        if dob is None or dob > date.today():
            flash("Enter a valid date of birth.", "error")
            return render_template("register.html")
        if height is None or weight is None:
            flash("Enter a valid height (cm) and weight (kg).", "error")
            return render_template("register.html")

        try:
            with db() as conn:
                with conn.cursor() as cur:
                    # %s placeholders keep user input separate from the SQL
                    cur.execute(
                        "INSERT INTO customers "
                        "(username, email, password_hash, customer_name, DOB, height, weight) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (username, email, generate_password_hash(password),
                         customer_name, dob, height, weight),
                    )
                conn.commit()
        except pymysql.err.IntegrityError:
            flash("That username or email is already taken.", "error")
            return render_template("register.html")

        flash("Account created. You can log in now.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT customer_ID, username, password_hash "
                    "FROM customers WHERE username = %s",
                    (username,),
                )
                user = cur.fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["customer_id"] = user["customer_ID"]
            session["username"] = user["username"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("profile"))

        flash("Incorrect username or password.", "error")

    return render_template("login.html")


@app.route("/profile")
@login_required
def profile():
    customer_id = session["customer_id"]
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT customer_name, username, email, DOB, height, weight "
                "FROM customers WHERE customer_ID = %s",
                (customer_id,),
            )
            customer = cur.fetchone()

            # most recent membership, or None if they don't have one yet
            cur.execute(
                "SELECT membership_status, benefits FROM membership "
                "WHERE customer_ID = %s ORDER BY membership_ID DESC LIMIT 1",
                (customer_id,),
            )
            membership = cur.fetchone()

            # note: pymysql returns TIME columns as timedelta objects,
            # so start_time prints like "9:00:00" in the template
            cur.execute(
                "SELECT class_ID, class_date, teacher_name, start_time, end_time "
                "FROM classes WHERE customer_ID = %s ORDER BY class_date, start_time",
                (customer_id,),
            )
            my_classes = cur.fetchall()

    if customer is None:  # account was deleted but the session is still alive
        session.clear()
        flash("Please log in again.", "error")
        return redirect(url_for("login"))

    return render_template(
        "profile.html", customer=customer, membership=membership, classes=my_classes
    )


# ---------------------------------------------------------------- workouts
# Replaces the old /team routes: a personal list the user can add to and remove from.

@app.route("/workouts")
@login_required
def workouts():
    with db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT workout_ID, workout_name, workout_length, workout_type "
                "FROM workouts WHERE customer_ID = %s ORDER BY workout_ID DESC",
                (session["customer_id"],),
            )
            my_workouts = cur.fetchall()

    return render_template("workouts.html", workouts=my_workouts)


@app.route("/workouts/add", methods=["POST"])
@login_required
def add_workout():
    workout_name = request.form.get("workout_name", "").strip()
    workout_type = request.form.get("workout_type", "").strip()
    workout_length = clean_int(request.form.get("workout_length"), 1, 600)  # minutes

    if (not workout_name or not workout_type or workout_length is None
            or len(workout_name) > 50 or len(workout_type) > 50):
        flash("Give the workout a name, a type and a length in minutes (1-600).", "error")
        return redirect(url_for("workouts"))

    with db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO workouts (customer_ID, workout_name, workout_length, workout_type) "
                "VALUES (%s, %s, %s, %s)",
                (session["customer_id"], workout_name, workout_length, workout_type),
            )
        conn.commit()

    flash("Workout added.", "success")
    return redirect(url_for("workouts"))


@app.route("/workouts/remove", methods=["POST"])
@login_required
def remove_workout():
    workout_id = clean_int(request.form.get("workout_id"), 1, 2_147_483_647)
    if workout_id is None:
        flash("Invalid workout.", "error")
        return redirect(url_for("workouts"))

    try:
        with db() as conn:
            with conn.cursor() as cur:
                # customer_ID in the WHERE clause stops users deleting each other's rows
                deleted = cur.execute(
                    "DELETE FROM workouts WHERE workout_ID = %s AND customer_ID = %s",
                    (workout_id, session["customer_id"]),
                )
            conn.commit()
    except pymysql.err.IntegrityError:
        # another table (content or customers) still points at this workout
        flash("That workout is linked to other data and can't be removed yet.", "error")
        return redirect(url_for("workouts"))

    if deleted:
        flash("Workout removed.", "success")
    else:
        flash("Workout not found.", "error")
    return redirect(url_for("workouts"))


# ---------------------------------------------------------------- logout

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
