from fastapi import FastAPI, UploadFile, HTTPException, File, Form, Request
from fastapi.responses import JSONResponse, FileResponse

import cups 
import tempfile

from pydantic import TypeAdapter
from typing import Any, TypedDict
import logging
import re
import subprocess
import os

from datetime import datetime

import uuid

from db.bucket import download_pdf_from_bucket

app = FastAPI()

# class PrintJob(BaseModel):
#     file: UploadFile = None
#     printer_name: str = "default_printer"
#     copies: int = 1

type_dict = {
    'batch' : '明細表',
    'packing' : '理貨單',
    'label' : '宅配貼紙'
}

printer_dict = {
    "router" : "FUJIFILM_Apeos_C5570_66_23_85",
    "1" : "Brother_HL_L2460DW",
    "2" : "Brother_HL_L2460DW_94ddf88e25fb",
    "3" : "Brother_HL_L2460DW_94ddf88e24e7",
    "4" : "Brother_HL_L2460DW_94ddf88e25e9",
    "5" : "Brother_HL_L2460DW_94ddf88e35fa"
}

phone_id = { 
    "red-1":"98BA3739-B0B8-4BE3-956F-CDA1240CA5A7",
    "purple-2": "17C41332-312D-4C65-AB6D-DF0061DF2709",
    "green-3": "C57DFDB5-2130-4C30-9A60-44D871D2D49B",
    "black-4": "9C8DB7C8-19A9-46FE-8B1A-D0A67F795AE2", 
    "white-5": "3443422A-FD19-412C-AC18-0B1ADD40292B",
    }

class PrintJob(TypedDict):
    sub: str
    type: str
    date_delivery: datetime
    device_id: str
    printer: str

logger = logging.getLogger(__name__)


def _norm_printer_name(name: str) -> str:
    text = re.sub(r"[\s\-]+", "_", (name or "").strip())
    return re.sub(r"_+", "_", text).strip("_").lower()


def _filter_printer_names(names) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = str(raw or "").strip()
        if not name or name.lower() == "destination":
            continue
        if "@" in name:
            continue
        if name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


def resolve_cups_printer_name(requested, available, default=None) -> str:
    """Map a devices.json printer name onto a CUPS queue.

    Same rules as ``df_production`` ``connectors.cups_print.resolve_cups_printer_name``:
    exact name, then a unique hyphen/underscore fold, then a unique substring,
    then the CUPS default. A real miss is 404 with the same detail string the
    API raises as ``FileNotFoundError``.
    """
    names = _filter_printer_names(available)
    if not names:
        raise HTTPException(status_code=503, detail="No printers found in CUPS")

    target = (requested or "").strip() or None
    if target is None:
        override = (os.environ.get("PRINT_CUPS_PRINTER") or "").strip()
        if override:
            if override in names:
                return override
            raise HTTPException(
                status_code=404,
                detail=(
                    f"PRINT_CUPS_PRINTER={override!r} is not a local CUPS queue "
                    f"({', '.join(names)})"
                ),
            )
        if default and default in names:
            return default
        return names[0]
    if target in names:
        return target

    wanted = _norm_printer_name(target)
    equal = [n for n in names if _norm_printer_name(n) == wanted]
    if len(equal) == 1:
        logger.info("CUPS printer %r matched local queue %r", target, equal[0])
        return equal[0]

    contained = [
        n
        for n in names
        if wanted and (wanted in _norm_printer_name(n) or _norm_printer_name(n) in wanted)
    ]
    if len(contained) == 1:
        logger.info("CUPS printer %r matched local queue %r", target, contained[0])
        return contained[0]

    if default and default in names:
        logger.warning(
            "CUPS printer %r not found among %s; using default %r",
            target,
            names,
            default,
        )
        return default

    raise HTTPException(
        status_code=404,
        detail=f"Printer '{target}' not found in local CUPS ({', '.join(names)})",
    )


def print_file_with_cups(file_path: str, printer_name: str = None):
    """Sends a file to a CUPS printer."""
    try:
        conn = cups.Connection()
        printers = conn.getPrinters() or {}
        default = conn.getDefault() if hasattr(conn, "getDefault") else None
    except cups.IPPError as e:
        raise HTTPException(status_code=500, detail=f"CUPS IPPError: {e.message}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"An unexpected error occurred: {str(e)}")

    target = resolve_cups_printer_name(printer_name, printers.keys(), default)

    try:
        # The printFile method handles various file formats (text, PDF, images, etc.)
        job_id = conn.printFile(target, file_path, f"FastAPI Job: {os.path.basename(file_path)}", {})
    except cups.IPPError as e:
        raise HTTPException(status_code=500, detail=f"CUPS IPPError: {e.message}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"An unexpected error occurred: {str(e)}")

    return {"message": "Print job submitted successfully", "job_id": job_id, "printer": target}


@app.get("/")
async def test_connection():
    return {"message": "Print Server Online"}

@app.get("/print-list/")
async def check_printer_list():
    try: 
        response = subprocess.check_output("lpstat -p | awk '{print $2}'", shell=True) 
        return {"message": f"Printer List: {response}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error retrieving printer list: {str(e)}")

@app.post("/print-pdf/")
async def print_pdf(
    file: UploadFile = File(...), 
    printer: str = Form(None)  # Change this line - use Form() instead of default parameter
):
    # Validate file type
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    # Save to temp directory
    temp_filename = f"/tmp/{uuid.uuid4()}.pdf"
    with open(temp_filename, "wb") as f:
        f.write(await file.read())
    
    try:
        result = print_file_with_cups(temp_filename, printer)
        return result

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Print failed: {str(e)}")

    finally:
        # Cleanup
        if os.path.exists(temp_filename):
            os.remove(temp_filename)

@app.post("/print-bucket/")
async def print_pdf_from_bucket(request:Request):
    body = await request.body()
    print(body)
    ta_req = TypeAdapter(PrintJob)
    req = ta_req.validate_json(body)
    # Save to temp directory

    date = req['date_delivery'].strftime('%Y-%m')
    # date = '2026-01'
    type_converted = type_dict[req['type']]
    print(type_converted)
    temp_filename = f"{uuid.uuid4()}.pdf"
    bucket_filename = f"{date}/{type_converted}/{req['sub']}_{type_converted}.pdf"
    await download_pdf_from_bucket(s3_object_key=bucket_filename, local_file_path=temp_filename)

    try:
        with open(temp_filename, 'rb') as file:
            file.read()
            result = print_file_with_cups(file, req['printer'])
            return result

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Print failed: {str(e)}")

    finally:
        # Cleanup
        if os.path.exists(temp_filename):
            os.remove(temp_filename)

# @app.post("/main/")
# async def print_on_main(request:Request):
#     body = await request.body()
#     print(body)
#     ta_req = TypeAdapter(PrintJob)
#     req = ta_req.validate_json(body)
#     return req

# @app.post("/brothers/")
# async def print_on_brothers(request:Request):
#     body = await request.body()
#     print(body)
#     ta_req = TypeAdapter(PrintJob)
#     req = ta_req.validate_json(body)
#     return req
    