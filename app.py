import os

import pymysql
from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
# needed for sessions (staying logged in) and for flash() messages
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-secret")


def get_db():
    """Open a new connection to the MariaDB container."""
    # the details come from the environment (.env / docker compose), not from this file
    return pymysql.connect(
        host=os.environ.get("DB_HOST", "db"),
        user=os.environ.get("DB_USER"),
        password=os.environ.get("DB_PASSWORD"),
        database=os.environ.get("DB_NAME"),
        cursorclass=pymysql.cursors.DictCursor,  # rows come back as dictionaries
    )


# pages
# these just show a template, nothing is saved on them

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/plans")
def plans():
    return render_template("plans.html")


@app.route("/friends")
def friends():
    return render_template("friends.html")


@app.route("/session_book")
def session_book():
    return render_template("session_book.html")


# accounts

@app.route("/register", methods=["GET", "POST"])
def register():
    # GET shows the empty form, POST means the form was submitted
    if request.method == "POST":
        username = request.form["username"].strip()
        email = request.form["email"].strip().lower()  # lowercase so Bob@x.com and bob@x.com match
        password = request.form["password"]
        customer_name = request.form["customer_name"].strip()
        dob = request.form["dob"]

        # height and weight arrive as text, so turn them into numbers first
        try:
            height = int(request.form["height"])
            weight = int(request.form["weight"])
        except ValueError:
            flash("Enter a valid height (cm) and weight (kg).", "error")
            return render_template("register.html")

        if not username or not email or not customer_name or not dob or len(password) < 8:
            flash("Fill in every box. Passwords need at least 8 characters.", "error")
            return render_template("register.html")

        # these limits match the column sizes in the database
        if len(username) > 50 or len(customer_name) > 50 or len(email) > 255:
            flash("Username and name can be 50 characters at most.", "error")
            return render_template("register.html")

        if not 50 <= height <= 272 or not 20 <= weight <= 500:
            flash("Enter a valid height (cm) and weight (kg).", "error")
            return render_template("register.html")

        conn = get_db()
        try:
            with conn.cursor() as cur:
                # %s placeholders keep user input separate from the SQL
                # the password is hashed, so the real password is never stored
                cur.execute(
                    "INSERT INTO customers "
                    "(username, email, password_hash, customer_name, DOB, height, weight) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (username, email, generate_password_hash(password),
                     customer_name, dob, height, weight),
                )
            conn.commit()
        except pymysql.err.IntegrityError:
            # happens when the username or email is already in the table
            flash("That username or email is already taken.", "error")
            return render_template("register.html")
        finally:
            conn.close()

        flash("Account created. You can log in now.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        conn = get_db()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT customer_ID, username, password_hash "
                "FROM customers WHERE email = %s",
                (email,),
            )
            user = cur.fetchone()  # None if no account has that email
        conn.close()

        # check_password_hash compares the typed password with the stored hash
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            # the navbar and the other pages use "user_id" to know someone is logged in
            session["user_id"] = user["customer_ID"]
            session["username"] = user["username"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(url_for("index"))

        flash("Incorrect email or password.", "error")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# workout plan

@app.route("/workout_plan", methods=["GET", "POST"])
def workout_plan():
    if not session.get("user_id"):
        flash("Please log in to build your workout plan.", "error")
        return redirect(url_for("login"))

    # POST = the "Add workout" form was submitted
    if request.method == "POST":
        workout_name = request.form["workout_name"].strip()
        workout_type = request.form["workout_type"]

        try:
            workout_length = int(request.form["workout_length"])
        except ValueError:
            flash("Enter the workout length in minutes.", "error")
            return redirect(url_for("workout_plan"))

        if not workout_name or len(workout_name) > 50 or len(workout_type) > 50:
            flash("Give the workout a name (50 characters at most).", "error")
            return redirect(url_for("workout_plan"))

        if not 1 <= workout_length <= 600:
            flash("Workout length must be between 1 and 600 minutes.", "error")
            return redirect(url_for("workout_plan"))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                # customer_ID ties the workout to whoever is logged in
                cur.execute(
                    "INSERT INTO workouts (customer_ID, workout_name, workout_length, workout_type) "
                    "VALUES (%s, %s, %s, %s)",
                    (session["user_id"], workout_name, workout_length, workout_type),
                )
            conn.commit()
        finally:
            conn.close()

        flash("Workout added.", "success")
        # redirect so refreshing the page doesn't add the workout twice
        return redirect(url_for("workout_plan"))

    # GET = just show the page, along with this user's saved workouts
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT workout_ID, workout_name, workout_length, workout_type, workout_description, workout_sets "
                "FROM workouts WHERE customer_ID = %s ORDER BY workout_ID",
                (session["user_id"],),
            )
            my_workouts = cur.fetchall()
    finally:
        conn.close()

    return render_template("workout_plan.html", workouts=my_workouts)


# ---------------------------------------------------------------- meal plan

@app.route("/meal_prep", methods=["GET", "POST"])
def meal_prep():
    if not session.get("user_id"):
        flash("Please log in to see your eating plan.", "error")
        return redirect(url_for("login"))

    if request.method == "POST":
        meal_name = request.form["meal_name"].strip()
        meal_type = request.form["meal_type"]
        description = request.form["description"].strip()

        if not meal_name or len(meal_name) > 50 or len(description) > 255:
            flash("Give the meal a name (50 characters at most). Descriptions can be 255 at most.", "error")
            return redirect(url_for("meal_prep"))

        if meal_type not in ["Breakfast", "Lunch", "Dinner"]:
            flash("Pick breakfast, lunch or dinner.", "error")
            return redirect(url_for("meal_prep"))

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO meal_plan (customer_ID, meal_name, meal_type, description) "
                    "VALUES (%s, %s, %s, %s)",
                    (session["user_id"], meal_name, meal_type, description),
                )
            conn.commit()
        finally:
            conn.close()

        flash("Meal added.", "success")
        return redirect(url_for("meal_prep"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT meal_ID, meal_name, meal_type, description "
                "FROM meal_plan WHERE customer_ID = %s ORDER BY meal_ID",
                (session["user_id"],),
            )
            my_meals = cur.fetchall()
    finally:
        conn.close()

    return render_template("meal_prep.html", meals=my_meals)

# ---------------------------------------------------------------- remove workout

@app.route("/remove_workout/<int:workout_id>", methods=["POST"])
def remove_workout(workout_id):
    if not session.get("user_id"):
        flash("Please log in first.", "error")
        return redirect(url_for("login"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM workouts WHERE workout_ID = %s AND customer_ID = %s",
                (workout_id, session["user_id"]),
            )
            conn.commit()

            if cur.rowcount == 0:
                flash("Workout not found.", "error")
            else:
                flash("Workout removed.", "success")
    finally:
        conn.close()

    return redirect(url_for("workout_plan"))


# ---------------------------------------------------------------- remove meal

@app.route("/remove_meal/<int:meal_id>", methods=["POST"])
def remove_meal(meal_id):
    if not session.get("user_id"):
        flash("Please log in first.", "error")
        return redirect(url_for("login"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM meal_plan WHERE meal_ID = %s AND customer_ID = %s",
                (meal_id, session["user_id"]),
            )
            conn.commit()

            if cur.rowcount == 0:
                flash("Meal not found.", "error")
            else:
                flash("Meal removed.", "success")
    finally:
        conn.close()

    return redirect(url_for("meal_prep"))
