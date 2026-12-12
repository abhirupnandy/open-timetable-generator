"""OpenAPI contract for the function-based Django views."""

from functools import cache
from http import HTTPStatus

from django.db import models
from pydantic.json_schema import models_json_schema

from accounts.views import COOKIE_NAME
from app.core.timetable_config import MAX_SOLVER_TIME_SECONDS, TimetableConfig
from app.data_io.seed import SeedOptions
from app.db.models import (
    AssignmentMode,
    GroupType,
    ResourceType,
    RoomType,
    SubjectType,
    UserRole,
    Weekday,
)
from records.models import Faculty, RoomAllocation, School
from records.views import BULK_DELETE_MODELS, READ_MODELS, BulkDeleteOptions
from timetable.cleanup import CleanupOptions
from timetable.data_views import XLSX
from timetable.exports import EXPORT_FILES, GLOBAL_ONLY_FILES
from timetable.views import SessionEditPayload

JSON = "application/json"
STRING = {"type": "string"}
INTEGER = {"type": "integer"}
NUMBER = {"type": "number"}
BOOLEAN = {"type": "boolean"}
DATETIME = {"type": "string", "format": "date-time"}
PASSWORD = {"type": "string", "format": "password", "writeOnly": True}
BINARY = {"type": "string", "format": "binary"}
PUBLIC = "Public"
SIGNED_IN = "Signed-in users"
STAFF = "Administrators and coordinators"
GLOBAL = "Global administrators"


def obj(properties, *required):
    schema = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(required)
    return schema


def array(items, **kwargs):
    return {"type": "array", "items": items, **kwargs}


def nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def enum(values, **kwargs):
    return {**STRING, "enum": list(values), **kwargs}


def ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def param(name, schema, description, *, location="query", required=False):
    return {
        "name": name,
        "in": location,
        "required": location == "path" or required,
        "schema": schema,
        "description": description,
    }


def operation(
    tag,
    summary,
    response=None,
    *,
    access=SIGNED_IN,
    description="",
    status=200,
    errors=(),
    body=None,
    body_required=True,
    media=JSON,
    upload_media=JSON,
    parameters=(),
    cookie=None,
):
    success = {"description": HTTPStatus(status).phrase}
    if isinstance(media, dict):
        success["content"] = {kind: {"schema": schema} for kind, schema in media.items()}
    elif response is not None:
        success["content"] = {media: {"schema": response}}
    if cookie:
        success["headers"] = {"Set-Cookie": {"description": cookie, "schema": STRING}}
    responses = {str(status): success}
    auth_errors = () if access == PUBLIC else (401,) if access == SIGNED_IN else (401, 403)
    for code in dict.fromkeys((*auth_errors, *errors)):
        responses[str(code)] = {
            "description": HTTPStatus(code).phrase,
            "content": {JSON: {"schema": ref("Error")}},
        }
    result = {
        "tags": [tag],
        "summary": summary,
        "description": f"Access: {access}." + (f" {description}" if description else ""),
        "responses": responses,
    }
    if access == PUBLIC:
        result["security"] = []
    if body is not None:
        result["requestBody"] = {
            "required": body_required,
            "content": {upload_media: {"schema": body}},
        }
    if parameters:
        result["parameters"] = list(parameters)
    return result


_RECORD_ENUMS = {
    "room_type": RoomType,
    "required_room_type": RoomType,
    "group_type": GroupType,
    "subject_type": SubjectType,
    "mode": AssignmentMode,
    "day": Weekday,
    "preferred_day_off": Weekday,
    "resource_type": ResourceType,
}


def record_schemas(model, *, defaults=None):
    """Describe the columns accepted by the record views and their serialized rows."""
    defaults = defaults or {}
    fields = {}
    relationships = {}
    required = []
    for field in model._meta.concrete_fields:
        name = field.attname
        if name in {"id", "created_at", "updated_at", "allocated_by_user_id"}:
            continue
        if name in _RECORD_ENUMS:
            schema = enum(_RECORD_ENUMS[name])
        elif field.choices:
            schema = enum(value for value, _ in field.choices)
        elif field.is_relation or isinstance(field, models.IntegerField):
            schema = INTEGER
        elif isinstance(field, models.BooleanField):
            schema = BOOLEAN
        elif name == "allowed_days":
            schema = array(enum(Weekday))
        else:
            schema = {**STRING, "maxLength": field.max_length}
            if isinstance(field, models.EmailField):
                schema["format"] = "email"
        fields[name] = nullable(schema) if field.null else schema
        if name in defaults:
            fields[name] = {**fields[name], "default": defaults[name]}
        elif not field.null:
            required.append(name)
        if field.is_relation and model is not Faculty:
            relationships[f"{field.name}_name"] = nullable(STRING)
    row = {"id": INTEGER, **fields, "created_at": DATETIME, "updated_at": DATETIME}
    if model is RoomAllocation:
        row["allocated_by_user_id"] = nullable(INTEGER)
    return obj({**row, **relationships}, *row), obj(fields, *required), obj(fields)


def add_records(paths, schemas):
    for resource, model in {"schools": School, "faculty": Faculty, **READ_MODELS}.items():
        name = model.__name__
        label = model._meta.verbose_name
        label_plural = "faculty members" if model is Faculty else model._meta.verbose_name_plural
        defaults = {"is_active": True} if model in {School, Faculty} else {}
        if model is Faculty:
            defaults["time_preference"] = "ANY"
        row, create, patch = record_schemas(model, defaults=defaults)
        schemas.update({name: row, f"{name}Create": create, f"{name}Patch": patch})
        response = ref(name)
        write_access = GLOBAL if resource in {"schools", "rooms"} else STAFF
        delete_access = write_access
        delete_errors = (404, 409) if resource in READ_MODELS else (404,)
        if resource == "rooms":
            delete_access = "Global administrators and the owning school's administrators"
            delete_errors = (403, 404, 409)
        id_name = {"schools": "school_id", "faculty": "faculty_id"}.get(resource, "row_id")
        school_filter = param("school_id", INTEGER, "Limit results to this school.")
        paths[f"/{resource}"] = {
            "get": operation(
                "Records",
                f"List {label_plural}",
                array(response),
                access=STAFF,
                parameters=() if model is School else (school_filter,),
                errors=(422,) if resource in READ_MODELS else (),
            ),
            "post": operation(
                "Records",
                f"Create {label}",
                response,
                access=write_access,
                body=ref(f"{name}Create"),
                status=201,
                errors=(404, 409)
                if model is Faculty
                else (409,)
                if model is School
                else (409, 422),
            ),
        }
        paths[f"/{resource}/{{{id_name}}}"] = {
            "parameters": [param(id_name, INTEGER, f"ID of the {label}.", location="path")],
            "get": operation("Records", f"Get {label}", response, access=STAFF, errors=(404,)),
            "patch": operation(
                "Records",
                f"Update {label}",
                response,
                access=write_access,
                body=ref(f"{name}Patch"),
                errors=(404, 409, 422) if resource in READ_MODELS else (404,),
            ),
            "delete": operation(
                "Records",
                f"Delete {label}",
                access=delete_access,
                status=204,
                errors=delete_errors,
            ),
        }
        if resource in BULK_DELETE_MODELS:
            paths[f"/{resource}/bulk-delete"] = {
                "post": operation(
                    "Records",
                    f"Delete selected {label_plural}",
                    access=delete_access,
                    status=204,
                    errors=(403, 404, 409, 422),
                    body=BulkDeleteOptions.model_json_schema(),
                    description="Deletes the selection in one transaction.",
                )
            }

    roster = obj(
        {"student_codes": array({**STRING, "minLength": 1, "maxLength": 50})}, "student_codes"
    )
    paths["/groups/{group_id}/students"] = {
        "parameters": [param("group_id", INTEGER, "Academic group ID.", location="path")],
        "get": operation("Records", "List direct student memberships", roster,
                         access=STAFF, errors=(404,)),
        "put": operation(
            "Records", "Replace direct student memberships", roster,
            access=STAFF, body=roster, errors=(404, 422),
            description="Link imported enrollment numbers to the group.",
        ),
    }

    row, create, _ = record_schemas(RoomAllocation, defaults={"is_active": True})
    schemas.update(RoomAllocation=row, RoomAllocationCreate=create)
    response = ref("RoomAllocation")
    paths["/room-allocations"] = {
        "get": operation("Records", "List room allocations", array(response), access=GLOBAL),
        "post": operation(
            "Records",
            "Create room allocation",
            response,
            access=GLOBAL,
            body=ref("RoomAllocationCreate"),
            status=201,
            errors=(422,),
        ),
    }


def add_accounts(paths, schemas):
    credentials = {"username": STRING, "password": PASSWORD}
    profile = {"full_name": STRING, "role": enum(UserRole)}
    links = {
        "faculty_employee_id": nullable(STRING),
        "school_id": nullable(INTEGER),
        "is_active": BOOLEAN,
    }
    user_fields = {
        "id": INTEGER,
        "username": STRING,
        **profile,
        **links,
        "school_name": nullable(STRING),
        "can_view_school_timetables": BOOLEAN,
        "last_login_at": nullable(DATETIME),
    }
    faculty_fields = {
        "employee_id": STRING,
        "name": STRING,
        "designation": STRING,
        "designation_label": STRING,
    }
    user_fields["faculty"] = nullable(obj(faculty_fields, *faculty_fields))
    schemas["User"] = obj(user_fields, *user_fields)
    user = ref("User")
    directory_fields = {
        key: user_fields[key]
        for key in ("id", "username", "full_name", "role", "school_name", "is_active")
    } | {"student_enrollment_number": nullable(STRING)}
    session = obj({"user": user, "token": {**STRING, "const": ""}}, "user", "token")
    account_input = {**credentials, **profile, **links, "password": {**PASSWORD, "minLength": 8}}
    cookie = f"Sets the HttpOnly {COOKIE_NAME} session cookie."
    paths.update(
        {
            "/auth/status": {
                "get": operation(
                    "Authentication",
                    "Check whether first-time setup is needed",
                    obj({"needs_setup": BOOLEAN}, "needs_setup"),
                    access=PUBLIC,
                )
            },
            "/auth/setup": {
                "post": operation(
                    "Authentication",
                    "Create the first administrator",
                    session,
                    access=PUBLIC,
                    status=201,
                    errors=(409, 422),
                    cookie=cookie,
                    body=obj(
                        {key: account_input[key] for key in ("username", "full_name", "password")},
                        "username",
                        "password",
                    ),
                )
            },
            "/auth/login": {
                "post": operation(
                    "Authentication",
                    "Sign in",
                    session,
                    access=PUBLIC,
                    errors=(401,),
                    cookie=cookie,
                    body=obj(credentials, *credentials),
                )
            },
            "/auth/logout": {
                "post": operation(
                    "Authentication",
                    "Sign out",
                    access=PUBLIC,
                    status=204,
                    cookie=f"Expires the {COOKIE_NAME} session cookie.",
                )
            },
            "/auth/me": {"get": operation("Authentication", "Get the current user", user)},
            "/auth/password": {
                "post": operation(
                    "Authentication",
                    "Change the current user's password",
                    user,
                    errors=(400, 422),
                    body=obj(
                        {
                            "current_password": PASSWORD,
                            "new_password": {**PASSWORD, "minLength": 8},
                        },
                        "current_password",
                        "new_password",
                    ),
                    cookie=cookie,
                )
            },
            "/users": {
                "get": operation("Accounts", "List user accounts", array(user), access=GLOBAL),
                "post": operation(
                    "Accounts",
                    "Create a user account",
                    user,
                    access=GLOBAL,
                    status=201,
                    body=obj(account_input, "username", "password", "role"),
                    errors=(404, 409, 422),
                ),
            },
            "/users/{user_id}": {
                "parameters": [param("user_id", INTEGER, "User ID.", location="path")],
                "patch": operation(
                    "Accounts",
                    "Update a user account",
                    user,
                    access=GLOBAL,
                    body=obj(account_input),
                    errors=(404, 422),
                ),
                "delete": operation(
                    "Accounts",
                    "Delete a user account",
                    access=GLOBAL,
                    status=204,
                    errors=(404, 409),
                ),
            },
            "/users/directory": {
                "get": operation(
                    "Accounts",
                    "List accounts in a single directory tab",
                    array(obj(directory_fields, *directory_fields)),
                    access=STAFF,
                    description=(
                        "School administrators see accounts in their school. "
                        "Coordinators see only faculty and student accounts in their school."
                    ),
                    parameters=(
                        param(
                            "type",
                            enum(["global-admins", "school-admins", "coordinators",
                                  "faculty", "students"]),
                            "Account type.",
                            required=True,
                        ),
                        param(
                            "school_id",
                            {**INTEGER, "minimum": 1},
                            "Filter coordinator, faculty, or student accounts by school.",
                        ),
                        param("status", enum(["active", "inactive"]), "Account status."),
                    ),
                    errors=(403, 422),
                ),
            },
            "/users/faculty-accounts": {
                "post": operation(
                    "Accounts",
                    "Create accounts for active faculty",
                    obj(
                        {
                            "created": array(
                                obj(
                                    {
                                        "username": STRING,
                                        "full_name": STRING,
                                        "email": STRING,
                                        "school": STRING,
                                        "password": {**STRING, "format": "password"},
                                    }
                                )
                            )
                        },
                        "created",
                    ),
                    access=GLOBAL,
                    status=201,
                    description="Returns temporary passwords for the newly created accounts.",
                )
            },
        }
    )


def add_workbooks(paths):
    counts = {"type": "object", "additionalProperties": INTEGER}
    issue = obj(
        {"sheet": STRING, "row": nullable(INTEGER), "column": nullable(STRING), "message": STRING},
        "sheet",
        "row",
        "column",
        "message",
    )
    tag = "Workbooks"
    import_result = obj(
        {"ok": BOOLEAN, "counts": counts, "issues": array(issue)}, "ok", "counts", "issues"
    )
    paths.update(
        {
            "/data/template": {
                "get": operation(
                    tag,
                    "Download the import template",
                    BINARY,
                    access=STAFF,
                    media=XLSX,
                    parameters=(
                        param("blank", {**BOOLEAN, "default": False}, "Omit example records."),
                    ),
                )
            },
            "/data/sample": {
                "get": operation(
                    tag,
                    "Download the sample workbook",
                    BINARY,
                    access=STAFF,
                    media=XLSX,
                    errors=(404,),
                )
            },
            "/data/export": {
                "get": operation(
                    tag,
                    "Export scheduling data as a workbook",
                    BINARY,
                    access=GLOBAL,
                    media=XLSX,
                )
            },
            "/data/import": {
                "post": operation(
                    tag,
                    "Import a scheduling workbook",
                    import_result,
                    access=GLOBAL,
                    errors=(400, 413),
                    body=BINARY,
                    upload_media=XLSX,
                    description=(
                        "Send the raw XLSX file (up to 20 MiB). A successful import replaces "
                        "scheduling data. Validation issues return HTTP 200 with ok=false."
                    ),
                )
            },
            "/data/seed": {
                "get": operation(
                    tag, "Get sample data seeder options", {"type": "object"}, access=GLOBAL
                ),
                "post": operation(
                    tag,
                    "Add a generated sample dataset",
                    import_result,
                    access=GLOBAL,
                    body=SeedOptions.model_json_schema(),
                    description="Creates sample scheduling records under a unique dataset prefix.",
                ),
            },
            "/data/student-roster": {
                "get": operation(
                    tag, "Download the student roster template", BINARY, access=GLOBAL, media=XLSX
                ),
                "post": operation(
                    tag,
                    "Import a roster into an existing or new group",
                    import_result,
                    access=GLOBAL,
                    errors=(413,),
                    body=obj(
                        {
                            "workbook": BINARY,
                            "email_domain": STRING,
                            "group_id": INTEGER,
                            "course_id": INTEGER,
                            "group_type": enum(GroupType),
                            "code": STRING,
                            "name": STRING,
                            "parent_group_id": INTEGER,
                            "capacity": INTEGER,
                            "replace": BOOLEAN,
                        },
                        "workbook",
                        "email_domain",
                    ),
                    upload_media="multipart/form-data",
                    description=(
                        "Supply group_id for an existing group, or course_id, group_type, code "
                        "and name for a new group. A new batch also needs a parent_group_id."
                    ),
                ),
            },
            "/data/summary": {
                "get": operation(tag, "Get scheduling record counts", counts, access=STAFF)
            },
            "/data/clear": {
                "post": operation(
                    tag,
                    "Clear scheduling data",
                    counts,
                    access=GLOBAL,
                    description="Clears scheduling data and keeps rooms and account scopes.",
                )
            },
            "/data/cleanup": {
                "post": operation(
                    tag,
                    "Clear all or selected scheduling records",
                    obj(
                        {"removed": counts, "rooms_retained": INTEGER},
                        "removed", "rooms_retained",
                    ),
                    access=GLOBAL,
                    errors=(409, 422),
                    body=CleanupOptions.model_json_schema(),
                    description=(
                        "Rooms remain in inventory, and deleting a school deletes its scoped "
                        "accounts. Clearing all unpublishes the current timetable."
                    ),
                )
            },
        }
    )


def add_timetable(paths, schemas, config, session_edit):
    config_fields = {
        "config": config,
        "summary": array(STRING),
        "enabled_optional_hard_constraints": array(STRING),
    }
    schemas["ConfigResponse"] = obj(config_fields, *config_fields)
    config_response = ref("ConfigResponse")
    run_status = enum(["running", "succeeded", "failed"])
    run_fields = {
        "id": STRING,
        "status": run_status,
        "stage": STRING,
        "started_at": DATETIME,
        "finished_at": nullable(DATETIME),
        "elapsed_seconds": NUMBER,
        "max_time_seconds": NUMBER,
        "session_count": INTEGER,
        "total_weighted_penalty": nullable(INTEGER),
        "solver_status": nullable(STRING),
        "error": nullable(STRING),
        "cancel_requested": BOOLEAN,
        "published": BOOLEAN,
        "source_run_id": nullable(STRING),
        "is_edited": BOOLEAN,
        "files": array({"anyOf": [STRING, obj({"name": STRING, "label": STRING}, "name")]}),
    }
    entry = obj(
        {
            "session_id": STRING,
            "day": STRING,
            "start_period": INTEGER,
            "end_period": INTEGER,
            "subject": STRING,
            "course_code": STRING,
            "course_name": STRING,
            "group_code": STRING,
            "group_name": STRING,
            "faculty": STRING,
            "faculty_code": STRING,
            "faculty_designation": STRING,
            "room": nullable(STRING),
            "school": nullable(STRING),
            "school_code": STRING,
        }
    )
    result = obj(
        {
            "entries": array(entry),
            "calendar": obj(
                {
                    "days": array(STRING),
                    "periods": array(
                        obj({"number": INTEGER, "start": nullable(STRING), "end": nullable(STRING)})
                    ),
                    "lunch_after_period": nullable(INTEGER),
                    "blocked_slots": array({"type": "object"}),
                    "group_blocked_slots": array({"type": "object"}),
                }
            ),
            "group_parents": {"type": "object", "additionalProperties": nullable(STRING)},
            "scope": STRING,
            "validation": obj(
                {
                    "is_valid": BOOLEAN,
                    "conflicts": INTEGER,
                    "violations": array(obj({"reason": STRING, "message": STRING})),
                }
            ),
            "score_report": {"type": "object"},
            "diagnostics": array(STRING),
        }
    )
    schemas["Run"] = obj(run_fields, *run_fields)
    detail = {
        **run_fields,
        "error_detail": nullable(STRING),
        "log": STRING,
        "result": nullable(result),
    }
    schemas["RunDetail"] = obj(detail, *detail)
    school_detail = {"id": STRING, "started_at": DATETIME, "result": result}
    schemas["SchoolFacultyRunDetail"] = obj(school_detail, *school_detail)
    faculty_scope = param(
        "scope",
        enum(["school-faculty"]),
        "An active faculty member can request published faculty schedules in their own school.",
    )
    run = ref("Run")
    run_detail = ref("RunDetail")
    occupied = obj(
        {
            "day": STRING,
            "start_period": INTEGER,
            "end_period": INTEGER,
            "subject": nullable(STRING),
            "group": nullable(STRING),
            "faculty": nullable(STRING),
        }
    )
    room = obj(
        {
            "id": INTEGER,
            "code": STRING,
            "name": STRING,
            "school_id": INTEGER,
            "is_shared": BOOLEAN,
            "occupied": array(occupied),
        }
    )
    tag = "Timetable"
    start_body = obj(
        {
            "max_time_seconds": nullable(
                {
                    **NUMBER,
                    "exclusiveMinimum": 0,
                    "maximum": MAX_SOLVER_TIME_SECONDS,
                }
            )
        }
    )
    paths.update(
        {
            "/timetable/config": {
                "get": operation(
                    "Constraints", "Get the solver configuration", config_response, access=STAFF
                ),
                "put": operation(
                    "Constraints",
                    "Save the solver configuration",
                    config_response,
                    access=GLOBAL,
                    body=config,
                    errors=(422,),
                ),
            },
            "/timetable/config/schema": {
                "get": operation(
                    "Constraints",
                    "Get the solver configuration JSON Schema",
                    {"type": "object"},
                    access=STAFF,
                )
            },
            "/timetable/config/reset": {
                "post": operation(
                    "Constraints",
                    "Reset the solver configuration",
                    config_response,
                    access=GLOBAL,
                )
            },
            "/timetable/runs": {
                "get": operation(
                    tag,
                    "List timetable runs",
                    array(run),
                    description="Returns up to 100 runs. Faculty see published, succeeded runs.",
                    parameters=(param("status_filter", run_status, "Filter by status for staff."),),
                ),
                "post": operation(
                    tag,
                    "Start a solver run",
                    run,
                    access=GLOBAL,
                    status=202,
                    errors=(409, 422),
                    body=start_body,
                    body_required=False,
                ),
            },
            "/timetable/runs/start": {
                "post": operation(
                    tag,
                    "Start a solver run (alternate endpoint)",
                    run,
                    access=GLOBAL,
                    status=202,
                    errors=(409, 422),
                    body=start_body,
                    body_required=False,
                )
            },
            "/timetable/runs/{run_id}": {
                "get": operation(
                    tag,
                    "Get a timetable run and its result",
                    {"anyOf": [run_detail, ref("SchoolFacultyRunDetail")]},
                    errors=(403, 404),
                    parameters=(faculty_scope,),
                ),
                "delete": operation(
                    tag,
                    "Delete a timetable run",
                    access=GLOBAL,
                    status=204,
                    errors=(404, 409),
                ),
            },
            "/timetable/runs/{run_id}/edit": {
                "post": operation(
                    tag,
                    "Save edits as a new timetable run",
                    run_detail,
                    access=STAFF,
                    status=201,
                    errors=(404, 409, 422),
                    body=obj({"edits": array(session_edit, minItems=1)}, "edits"),
                )
            },
            "/timetable/runs/{run_id}/pdf": {
                "get": operation(
                    tag,
                    "Download or preview a timetable PDF",
                    BINARY,
                    media="application/pdf",
                    errors=(403, 409, 422),
                    description="Faculty can print personal or school faculty schedules.",
                    parameters=(
                        faculty_scope,
                        param(
                            "school", STRING, "Filter by school name. Global administrators only."
                        ),
                        param(
                            "by",
                            enum(["group", "faculty", "room"], default="group"),
                            "Group pages by.",
                        ),
                        param(
                            "entity",
                            array(STRING),
                            "Entity codes or names. Repeat for multiple values.",
                        ),
                        param(
                            "download", {**BOOLEAN, "default": False}, "Return as an attachment."
                        ),
                    ),
                )
            },
            "/timetable/runs/{run_id}/files/{filename}": {
                "get": operation(
                    tag,
                    "Download a timetable export or run artifact",
                    media={XLSX: BINARY, "text/csv": STRING, JSON: {"type": "object"}},
                    errors=(403, 404),
                    description=(
                        "CSV and XLSX exports respect school scope. JSON artifacts require "
                        "global administrator access."
                    ),
                    parameters=(
                        param(
                            "filename",
                            enum([*EXPORT_FILES, *sorted(GLOBAL_ONLY_FILES)]),
                            "File to download.",
                            location="path",
                        ),
                    ),
                )
            },
            "/rooms/availability": {
                "get": operation(
                    tag,
                    "Get occupied slots for visible rooms",
                    obj({"run_id": STRING, "rooms": array(room)}, "run_id", "rooms"),
                    errors=(404, 422),
                    description="Hides session details for bookings outside the caller's scope.",
                    parameters=(
                        param("run_id", STRING, "Succeeded run ID.", required=True),
                        param("room_id", INTEGER, "Limit results to one room."),
                    ),
                )
            },
        }
    )
    for action in ("cancel", "publish", "unpublish"):
        paths[f"/timetable/runs/{{run_id}}/{action}"] = {
            "post": operation(
                tag,
                f"{action.capitalize()} a timetable run",
                run,
                access=GLOBAL,
                errors=(404, 409),
            )
        }
    for path, item in paths.items():
        if "{run_id}" in path:
            item["parameters"] = [param("run_id", STRING, "Run ID.", location="path")]


@cache
def openapi_document():
    model_refs, definitions = models_json_schema(
        [(TimetableConfig, "validation"), (SessionEditPayload, "validation")],
        ref_template="#/components/schemas/{model}",
    )
    schemas = {**definitions["$defs"], "Error": obj({"detail": STRING}, "detail")}
    paths = {}
    add_accounts(paths, schemas)
    add_records(paths, schemas)
    add_workbooks(paths)
    add_timetable(
        paths,
        schemas,
        model_refs[TimetableConfig, "validation"],
        model_refs[SessionEditPayload, "validation"],
    )
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Open Timetable Generator API",
            "version": "1.0.0",
            "description": (
                "Sign in to Timetable Generator in this browser or use POST /auth/login here. "
                "Swagger UI sends the same-origin session cookie automatically. If you already "
                "have a bearer token, you can also use Authorize."
            ),
        },
        "servers": [{"url": "/api/v1"}],
        "security": [{"SessionCookie": []}, {"BearerAuth": []}],
        "paths": paths,
        "components": {
            "schemas": schemas,
            "securitySchemes": {
                "SessionCookie": {"type": "apiKey", "in": "cookie", "name": COOKIE_NAME},
                "BearerAuth": {"type": "http", "scheme": "bearer"},
            },
        },
    }
