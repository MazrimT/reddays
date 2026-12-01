from flask import Flask, render_template

# views
from app.views.index import index

app = Flask(__name__)

# register views
app.register_blueprint(index)


### error handlers ###
def page_not_found(e):
    return render_template("404.html")


app.register_error_handler(404, page_not_found)


def other_errors(e):
    # for 500s Flask wraps the real exception in e.original_exception
    original = getattr(e, "original_exception", None)
    if original is not None:
        app.logger.error("Unhandled exception", exc_info=original)

    return (
        render_template(
            "other_errors.html",
            error=e,
            original=original,
        ),
        getattr(e, "code", 500),
    )


[app.register_error_handler(error, other_errors) for error in [400, 403, 410, 500]]
