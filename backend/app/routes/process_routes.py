from flask import Blueprint, request, current_app
from ..services.process_service import ProcessService
from ..models.process import ProcessCategoryEnum
from ..utils.responses import success_response, error_response
from ..security.permissions import Permission, require_permission

process_bp = Blueprint("processes", __name__, url_prefix="/api/v1/processes")


def get_db_session():
    return current_app.extensions["sqlalchemy_session"]()


@process_bp.route("", methods=["GET"])
@require_permission(Permission.PROCESSES_READ)
def get_processes():
    active_only = request.args.get("active_only", "false").lower() == "true"
    session = get_db_session()
    try:
        processes = ProcessService.list_processes(session, active_only=active_only)
        return success_response(data=processes, meta={"total": len(processes)})
    finally:
        session.close()


@process_bp.route("/categories", methods=["GET"])
@require_permission(Permission.PROCESSES_READ)
def get_categories():
    categories = [c.value for c in ProcessCategoryEnum]
    return success_response(data=categories)


@process_bp.route("/<int:process_id>", methods=["GET"])
@require_permission(Permission.PROCESSES_READ)
def get_process(process_id: int):
    session = get_db_session()
    try:
        process = ProcessService.get_process_by_id(session, process_id)
        if not process:
            return error_response(message="Process definition not found", status_code=404)
        return success_response(data=process)
    finally:
        session.close()


@process_bp.route("", methods=["POST"])
@require_permission(Permission.PROCESSES_WRITE)
def create_process():
    data = request.get_json() or {}
    session = get_db_session()
    try:
        process, err = ProcessService.create_process(session, data)
        if err:
            return error_response(message=err, status_code=400)
        return success_response(data=process, message="Process definition created successfully", status_code=201)
    finally:
        session.close()


@process_bp.route("/<int:process_id>", methods=["PUT"])
@require_permission(Permission.PROCESSES_WRITE)
def update_process(process_id: int):
    data = request.get_json() or {}
    session = get_db_session()
    try:
        process, err = ProcessService.update_process(session, process_id, data)
        if err:
            status_code = 404 if err == "Process not found" else 400
            return error_response(message=err, status_code=status_code)
        return success_response(data=process, message="Process definition updated successfully")
    finally:
        session.close()


@process_bp.route("/<int:process_id>", methods=["DELETE"])
@require_permission(Permission.PROCESSES_WRITE)
def delete_process(process_id: int):
    session = get_db_session()
    try:
        ok, err = ProcessService.delete_process(session, process_id)
        if not ok:
            return error_response(message=err or "Deletion failed", status_code=404)
        return success_response(message="Process definition deactivated successfully")
    finally:
        session.close()


@process_bp.route("/machines", methods=["GET"])
@require_permission(Permission.MACHINES_READ)
def get_machines():
    operational_only = request.args.get("operational_only", "false").lower() == "true"
    session = get_db_session()
    try:
        machines = ProcessService.list_machines(session, operational_only=operational_only)
        return success_response(data=machines, meta={"total": len(machines)})
    finally:
        session.close()


@process_bp.route("/machines", methods=["POST"])
@require_permission(Permission.MACHINES_WRITE)
def create_machine():
    data = request.get_json() or {}
    session = get_db_session()
    try:
        machine, err = ProcessService.create_machine(session, data)
        if err:
            return error_response(message=err, status_code=400)
        return success_response(data=machine, message="Machine registered successfully", status_code=201)
    finally:
        session.close()


@process_bp.route("/machines/<int:machine_id>", methods=["PUT"])
@require_permission(Permission.MACHINES_WRITE)
def update_machine(machine_id: int):
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response(
            message="A valid JSON object is required",
            status_code=400
        )

    session = get_db_session()

    try:
        machine, err = ProcessService.update_machine(
            session,
            machine_id,
            data
        )

        if err:
            status_code = 404 if err == "Machine not found" else 400

            return error_response(
                message=err,
                status_code=status_code
            )

        return success_response(
            data=machine,
            message="Machine updated successfully"
        )

    finally:
        session.close()
