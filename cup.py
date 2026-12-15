import cups

conn = cups.Connection()

printers = conn.getPrinters()
if not printers:
    raise RuntimeError("No printers available")

printer_name = next(iter(printers.keys()))

options = {
    "copies": "1",                    
    "media": "A4",                    
    "sides": "two-sided-long-edge",  
    "page-ranges": "1-2",             
    "prettyprint": "True",            
}

file_path = "./Taxation2.pdf"
job_id = conn.printFile(printer_name, file_path, "My Print Job", options)

print(f"Print job submitted, ID: {job_id}")