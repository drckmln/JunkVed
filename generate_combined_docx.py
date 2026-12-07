import docx
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

def set_cell_background(cell, fill_hex):
    shading_elm = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading_elm)

def set_cell_margins(cell, top=60, bottom=60, left=75, right=75):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def set_table_borders(table):
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:left w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:right w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f'  <w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)

def add_table_generic(doc, headers, data, col_widths, center_cols=[0], right_cols=[], total_row=None):
    num_cols = len(headers)
    table = doc.add_table(rows=0, cols=num_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(table)

    # Header Row
    header_tr = table.add_row()
    for idx, text in enumerate(headers):
        cell = header_tr.cells[idx]
        cell.width = col_widths[idx]
        set_cell_background(cell, 'F2F2F2')
        set_cell_margins(cell, top=70, bottom=70, left=80, right=80)
        p = cell.paragraphs[0]
        if idx in right_cols:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif idx in center_cols:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.15
        r = p.add_run(text)
        r.bold = True
        r.font.name = 'Times New Roman'
        r.font.size = Pt(9.5)

    for item in data:
        row = table.add_row()
        if item[0] is None:
            # Category Header row (Merge all cells)
            a = row.cells[0]
            for c_idx in range(1, num_cols):
                a.merge(row.cells[c_idx])
            set_cell_background(a, 'EAEAEA')
            set_cell_margins(a, top=60, bottom=60, left=80, right=80)
            p = a.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            r = p.add_run(item[1])
            r.bold = True
            r.font.name = 'Times New Roman'
            r.font.size = Pt(9.5)
        else:
            for idx in range(num_cols):
                cell = row.cells[idx]
                cell.width = col_widths[idx]
                set_cell_margins(cell, top=45, bottom=45, left=70, right=70)
                p = cell.paragraphs[0]
                if idx in right_cols:
                    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                elif idx in center_cols:
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                else:
                    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.line_spacing = 1.15
                r = p.add_run(str(item[idx]))
                r.font.name = 'Times New Roman'
                r.font.size = Pt(9.0)

    # Optional Total Row
    if total_row:
        t_row = table.add_row()
        label_cell = t_row.cells[0]
        merge_until = total_row['price_col'] - 1
        for c_idx in range(1, merge_until + 1):
            label_cell.merge(t_row.cells[c_idx])
        set_cell_background(label_cell, 'DFDFDF')
        set_cell_margins(label_cell, top=60, bottom=60, left=80, right=80)
        p_lbl = label_cell.paragraphs[0]
        p_lbl.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p_lbl.paragraph_format.space_before = Pt(0)
        p_lbl.paragraph_format.space_after = Pt(0)
        r_lbl = p_lbl.add_run(total_row['label'])
        r_lbl.bold = True
        r_lbl.font.name = 'Times New Roman'
        r_lbl.font.size = Pt(9.5)

        # Price cell
        p_cell = t_row.cells[total_row['price_col']]
        set_cell_background(p_cell, 'DFDFDF')
        set_cell_margins(p_cell, top=60, bottom=60, left=80, right=80)
        p_pr = p_cell.paragraphs[0]
        p_pr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p_pr.paragraph_format.space_before = Pt(0)
        p_pr.paragraph_format.space_after = Pt(0)
        r_pr = p_pr.add_run(total_row['amount'])
        r_pr.bold = True
        r_pr.font.name = 'Times New Roman'
        r_pr.font.size = Pt(9.5)

        # Remaining cells after price column if any
        if total_row['price_col'] < num_cols - 1:
            rest_cell = t_row.cells[total_row['price_col'] + 1]
            for c_idx in range(total_row['price_col'] + 2, num_cols):
                rest_cell.merge(t_row.cells[c_idx])
            set_cell_background(rest_cell, 'DFDFDF')
            p_rst = rest_cell.paragraphs[0]
            p_rst.paragraph_format.space_before = Pt(0)
            p_rst.paragraph_format.space_after = Pt(0)

    return table

def build_combined_hardware_pricing_only(filename):
    doc = Document()

    # Page Margins: 1.0 inch
    for section in doc.sections:
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)

    # Main Title
    h1 = doc.add_paragraph()
    h1.paragraph_format.space_before = Pt(0)
    h1.paragraph_format.space_after = Pt(8)
    h1.paragraph_format.line_spacing = 1.15
    run1 = h1.add_run('5. Planned Tools and Components')
    run1.bold = True
    run1.font.size = Pt(12)
    run1.font.name = 'Times New Roman'

    # =========================================================================
    # SECTION 5.1: HARDWARE REQUIREMENTS (WITH ESTIMATED PRICING)
    # =========================================================================
    h2_hw = doc.add_paragraph()
    h2_hw.paragraph_format.space_before = Pt(4)
    h2_hw.paragraph_format.space_after = Pt(8)
    h2_hw.paragraph_format.line_spacing = 1.15
    r2_hw = h2_hw.add_run('5.1 Hardware Requirements')
    r2_hw.bold = True
    r2_hw.font.size = Pt(12)
    r2_hw.font.name = 'Times New Roman'

    p_intro_hw = doc.add_paragraph()
    p_intro_hw.paragraph_format.first_line_indent = Inches(0.5)
    p_intro_hw.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_intro_hw.paragraph_format.line_spacing = 1.35
    p_intro_hw.paragraph_format.space_after = Pt(10)
    r_ihw = p_intro_hw.add_run(
        'This section lists the hardware components, quantities, estimated unit costs, and total budget '
        'needed to build JunkVend, the IoT-based smart PET bottle collection and recycling management '
        'system for MATA Compound, Barangay Culiat, Quezon City. Table 1 summarizes the components, '
        'their quantities, estimated market prices in Philippine Pesos (PHP), and their technical '
        'specifications. The purpose of the major components is explained after the table.'
    )
    r_ihw.font.name = 'Times New Roman'

    p_cap1 = doc.add_paragraph()
    p_cap1.paragraph_format.space_before = Pt(8)
    p_cap1.paragraph_format.space_after = Pt(4)
    r_cap1 = p_cap1.add_run('Table 1. Hardware Components and Estimated Budget of JunkVend')
    r_cap1.italic = True
    r_cap1.font.name = 'Times New Roman'
    r_cap1.font.size = Pt(11)

    hardware_table_data = [
        # Category 1
        (None, 'Controllers and Processing', '', '', ''),
        ('1', 'Raspberry Pi 5 (with active cooler)', '1', '₱5,800.00', '8 GB RAM; runs the bottle classification model, kiosk UI, and Wi-Fi/cloud communication'),
        ('2', 'ESP32 development board', '1', '₱220.00', 'Dual-core, built-in Wi-Fi; controls real-time sensors and motors over UART'),
        ('3', 'microSD card (Class 10 U3)', '1', '₱350.00', '32 GB or higher; stores the 64-bit OS, AI model, and local offline database'),
        # Category 2
        (None, 'Sensors and Input', '', '', ''),
        ('4', 'Camera module (RPi Cam 3 / USB Cam)', '1', '₱1,850.00', 'Sony IMX708 PDAF autofocus; captures bottle images for AI inspection'),
        ('5', 'IR/photoelectric sensor (E18-D80NK)', '1', '₱180.00', 'Adjustable optical proximity sensor; detects bottle insertion in cradle'),
        ('6', 'Load cell with HX711 amplifier', '1', '₱190.00', '5 kg bar load cell; measures bottle weight to detect liquid fraud and non-empty items'),
        ('7', 'Ultrasonic sensor (JSN-SR04T)', '1', '₱380.00', 'IP67 waterproof sensor; measures storage fill level to prevent bin overflow'),
        ('8', 'QR code scanner module (GM65)', '1', '₱1,250.00', '1D/2D CMOS module; reads the resident QCitizen ID barcode/QR code instantly'),
        ('9', 'LED lighting strip (12V White)', '1', '₱150.00', 'Diffused LED strip; provides consistent illumination inside the imaging chamber'),
        # Category 3
        (None, 'Actuators and Mechanical Parts', '', '', ''),
        ('10', 'DC gear motor (12V High-Torque)', '1', '₱450.00', 'Drives the bottle intake feeding/singulation mechanism'),
        ('11', 'Motor driver (L298N / BTS7960)', '1', '₱180.00', 'Dual H-bridge; controls feeding motor speed and rotation direction'),
        ('12', 'Servo motor (MG996R Metal Gear)', '1', '₱280.00', 'High-torque metal-gear servo; operates the two-way reject/accept chute gate'),
        ('13', 'Input hopper, chute, & cradle', '1 set', '₱1,500.00', 'Custom 3D-printed and acrylic guides that direct bottles through the scan cradle'),
        ('14', 'Internal storage bin (60L)', '1', '₱450.00', 'Heavy-duty plastic bin holding accepted PET bottles with access hatch'),
        ('15', 'Frame and enclosure cabinet', '1', '₱3,500.00', 'Weather-resistant plywood, acrylic, and sheet metal kiosk housing with vents'),
        # Category 4
        (None, 'Display and Output', '', '', ''),
        ('16', 'Capacitive Touchscreen Display (7")', '1', '₱2,800.00', '1024x600 IPS HDMI+USB touchscreen; displays interactive instructions and point balances'),
        ('17', 'Thermal receipt printer (CSN-A2)', '1', '₱1,650.00', '58 mm embedded printer; prints transaction vouchers with points and reference barcodes'),
        ('18', 'Thermal paper rolls (Pack of 5)', '1 pack', '₱120.00', '57x30 mm thermal paper rolls for transaction receipts'),
        ('19', 'Buzzer and LED status indicators', '1 set', '₱60.00', 'Provides instant audio and visual status cues for accepted, rejected, and full states'),
        # Category 5
        (None, 'Power and Wiring', '', '', ''),
        ('20', 'Power supply for RPi 5 (5V 5A USB-C)', '1', '₱850.00', 'Official 27W regulated power supply to prevent CPU undervoltage throttling'),
        ('21', '12V 10A power supply (SMPS)', '1', '₱550.00', 'Industrial switching power supply; powers motors, printer, and buck modules'),
        ('22', 'DC-DC Buck converters (XL4015)', '2', '₱180.00', 'Steps down 12V to isolated 6V (servo/printer) and 5V (ESP32/sensors) at ₱90 each'),
        ('23', 'Logic level shifter (4-channel)', '1', '₱35.00', 'Safely converts 5V sensor signals to 3.3V for ESP32 GPIO protection'),
        ('24', 'Fuse, power switch, emergency stop', '1 set', '₱220.00', 'IEC C14 5A fused inlet, rocker switch, and emergency stop button for electrical safety'),
        ('25', 'Terminal blocks & Dupont wires', '1 set', '₱350.00', 'ESP32 screw shield, terminal blocks, and color-coded Dupont wiring'),
        ('26', 'Cable management & 40mm fan', '1 set', '₱300.00', 'Spiral wrap, heat shrink, zip ties, and active cooling exhaust fan'),
    ]

    add_table_generic(
        doc,
        headers=['No.', 'Component', 'Quantity', 'Est. Price (PHP)', 'Specification / Use'],
        data=hardware_table_data,
        col_widths=[Inches(0.4), Inches(2.1), Inches(0.7), Inches(1.15), Inches(2.35)],
        center_cols=[0, 2],
        right_cols=[3],
        total_row={'label': 'Total Estimated Hardware Budget:', 'price_col': 3, 'amount': '₱23,945.00'}
    )

    p_purp_hw_title = doc.add_paragraph()
    p_purp_hw_title.paragraph_format.space_before = Pt(16)
    p_purp_hw_title.paragraph_format.space_after = Pt(6)
    r_pht = p_purp_hw_title.add_run('Purpose of the Major Components')
    r_pht.bold = True
    r_pht.italic = True
    r_pht.font.name = 'Times New Roman'
    r_pht.font.size = Pt(12)

    hw_purpose_paragraphs = [
        (
            'Controllers and processing.',
            ' The Raspberry Pi 5 is the main processing unit. It runs the trained image classification model '
            'that decides whether a bottle is an accepted PET bottle and which category it belongs to (PET Small, '
            'PET Medium, or PET Large). It also handles Wi-Fi communication with the cloud database and dashboards. '
            'The board uses a 2.4 GHz quad-core Arm Cortex-A76 processor, has built-in dual-band Wi-Fi, and provides '
            'a 40-pin GPIO header and two camera connectors (Raspberry Pi Ltd, n.d.). The ESP32 serves as the '
            'microcontroller that reads the IR sensor, load cell, and ultrasonic sensor, drives the motor and servo, '
            'and exchanges data with the Raspberry Pi 5. The ESP32 is designed for IoT applications and integrates '
            'Wi-Fi and Bluetooth (Espressif Systems, n.d.). Using two controllers lets the ESP32 handle real-time '
            'sensor and motor control while the Raspberry Pi 5 handles the heavier image processing.'
        ),
        (
            'Sensors and input.',
            ' The camera module captures an image of each bottle, supported by an LED lighting strip so that '
            'images remain consistent under different room conditions. The IR or photoelectric sensor detects when '
            'a bottle enters the processing area so that the image capture and weighing happen at the correct moment. '
            'The load cell with HX711 amplifier measures the weight of each bottle, which is recorded in the '
            'transaction. The HX711 is a 24-bit analog-to-digital converter designed for weigh scales that connects '
            'directly to a load cell (Avia Semiconductor, n.d.). The ultrasonic sensor measures the distance to the '
            'bottles inside the storage bin to estimate the fill level and trigger a collection notification when '
            'the threshold is reached. The JSN-SR04T / HC-SR04 measures distances from 2 cm to 400 cm and operates '
            'at 5 V (ElecFreaks, n.d.), which is why a logic level shifter is needed before its echo signal reaches '
            'the 3.3 V ESP32 pins. The QR code scanner reads the resident\'s QCitizen ID to identify the account '
            'that will receive the earned amount.'
        ),
        (
            'Actuators and mechanical parts.',
            ' The DC gear motor, controlled by the motor driver, powers the feeding or singulation mechanism '
            'that separates the bottles so they can be inspected one at a time. The L298N motor driver is a dual '
            'full-bridge driver that can drive DC motors (STMicroelectronics, n.d.). The servo motor operates the '
            'reject chute gate, which sends accepted bottles to the storage bin and non-PET or unidentified objects '
            'to the reject tray. The hopper, chute, storage bin, and frame form the physical structure that guides '
            'and holds the bottles.'
        ),
        (
            'Display and output.',
            ' The touchscreen display (or I2C LCD) shows the bottle category, weight, the fixed value applied, '
            'the amount earned, and the storage status so the resident can follow each transaction. The thermal '
            'receipt printer provides a printed record of the transaction and the accumulated balance. The buzzer '
            'and LED indicators give quick audio and visual feedback for accepted, rejected, and full states.'
        ),
        (
            'Power and wiring.',
            ' The Raspberry Pi 5 requires a dedicated 5V 5A supply, while the motors and printer are powered '
            'by a separate 12V supply. Buck converters lower the voltage for the ESP32, sensors, and servo, and a '
            'logic level shifter protects the 3.3V pins from 5V signals. The fuse, power switch, and emergency stop '
            'button protect the users and the components, and the breadboard, jumper wires, and terminal blocks '
            'are used for prototyping and secure connections.'
        )
    ]

    for lead, body in hw_purpose_paragraphs:
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Inches(0.5)
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing = 1.35
        p.paragraph_format.space_after = Pt(8)
        r_lead = p.add_run(lead)
        r_lead.bold = True
        r_lead.font.name = 'Times New Roman'
        r_body = p.add_run(body)
        r_body.font.name = 'Times New Roman'

    # =========================================================================
    # SECTION 5.2: SOFTWARE REQUIREMENTS (ORIGINAL FORMAT - NO PRICING)
    # =========================================================================
    doc.add_page_break()

    h2_sw = doc.add_paragraph()
    h2_sw.paragraph_format.space_before = Pt(8)
    h2_sw.paragraph_format.space_after = Pt(8)
    h2_sw.paragraph_format.line_spacing = 1.15
    r2_sw = h2_sw.add_run('5.2 Software Requirements')
    r2_sw.bold = True
    r2_sw.font.size = Pt(12)
    r2_sw.font.name = 'Times New Roman'

    p_intro_sw = doc.add_paragraph()
    p_intro_sw.paragraph_format.first_line_indent = Inches(0.5)
    p_intro_sw.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_intro_sw.paragraph_format.line_spacing = 1.35
    p_intro_sw.paragraph_format.space_after = Pt(10)
    r_isw = p_intro_sw.add_run(
        'This section lists the software components, development tools, programming languages, '
        'and cloud platforms needed to build JunkVend, the IoT-based smart PET bottle collection '
        'and recycling management system for MATA Compound, Barangay Culiat, Quezon City. '
        'Table 2 summarizes the components, their types or categories, and their specifications or '
        'use. The purpose of the major components is explained after the table.'
    )
    r_isw.font.name = 'Times New Roman'

    p_cap2 = doc.add_paragraph()
    p_cap2.paragraph_format.space_before = Pt(8)
    p_cap2.paragraph_format.space_after = Pt(4)
    r_cap2 = p_cap2.add_run('Table 2. Software Components of JunkVend')
    r_cap2.italic = True
    r_cap2.font.name = 'Times New Roman'
    r_cap2.font.size = Pt(11)

    software_table_data = [
        # Category 1
        (None, 'Development Tools and IDEs', '', ''),
        ('1', 'Arduino IDE', 'Open-source IDE', 'Version 2.x; develops, compiles, and flashes firmware to the ESP32 microcontroller'),
        ('2', 'Visual Studio Code', 'Source-code editor', 'Multi-language IDE for Python backend, Kiosk UI, and web dashboard development'),
        # Category 2
        (None, 'Programming Languages and Runtimes', '', ''),
        ('3', 'Python', 'Programming language', 'Version 3.10+; runs state machine, AI inference, serial communications, and cloud sync on RPi 5'),
        ('4', 'C / C++', 'Programming language', 'Embedded C++ for ESP32 real-time sensor polling, interrupt handling, and PWM servo control'),
        ('5', 'JavaScript, HTML5, CSS3', 'Web frontend stack', 'ES6+; builds the interactive on-machine Kiosk UI and the Barangay Admin Web Dashboard'),
        ('6', 'SQL', 'Query language', 'PostgreSQL dialect; defines database schema, transactional ledgers, and reward queries'),
        # Category 3
        (None, 'Operating Systems', '', ''),
        ('7', 'Raspberry Pi OS', 'Linux OS (Debian)', '64-bit; provides the multitasking operating system for the Raspberry Pi 5 single-board computer'),
        # Category 4
        (None, 'Computer Vision and Machine Learning', '', ''),
        ('8', 'Ultralytics YOLOv8 (ONNX format)', 'Neural network model', 'YOLOv8n-cls; classifies bottles into pet_small, pet_medium, pet_large, and non_pet'),
        ('9', 'ONNX Runtime', 'Inference engine', 'Cross-platform runtime executing AI inference on the Raspberry Pi 5 CPU within 20–30 ms'),
        ('10', 'OpenCV', 'Vision library', 'Python cv2; handles frame acquisition, image preprocessing, resizing, and normalization'),
        # Category 5
        (None, 'Databases and Data Management', '', ''),
        ('11', 'Supabase (Cloud PostgreSQL)', 'Managed cloud BaaS', 'Relational cloud database storing citizen records, transaction ledgers, and machine telemetry'),
        ('12', 'SQLite', 'Embedded database', 'Local edge database on RPi 5 providing offline transaction caching when internet is unavailable'),
        # Category 6
        (None, 'Web Applications and User Interfaces', '', ''),
        ('13', 'On-Machine Kiosk Web App', 'Client-side web app', 'Touchscreen interface guiding residents through ID scan, bottle insertion, and point redemption'),
        ('14', 'Barangay Admin Dashboard', 'Responsive web app', 'Web portal for barangay officials to monitor bin fill level, collection logs, and analytics'),
        # Category 7
        (None, 'IoT Communication and Protocols', '', ''),
        ('15', 'PySerial & ArduinoJson', 'Communication libraries', 'Handles two-way JSON packet exchange over USB UART Serial (115200 baud) between RPi and ESP32'),
        ('16', 'WebSockets', 'Network protocol', 'Delivers instantaneous, low-latency UI state sync between Python backend and the Kiosk frontend'),
        ('17', 'Supabase Realtime', 'WebSocket CDC protocol', 'Pushes database row changes directly to the admin dashboard without periodic HTTP polling'),
        # Category 8
        (None, 'Cloud Services and External APIs', '', ''),
        ('18', 'Semaphore SMS API', 'Cellular SMS gateway', 'Philippine SMS API sending automated bin-full dispatch alerts to barangay collection personnel'),
        # Category 9
        (None, 'Simulation, CAD, and Testing Tools', '', ''),
        ('19', 'Autodesk Fusion 360 / SolidWorks', '3D CAD software', 'Models 3D bottle cradle, mechanical diverter gate, sensor brackets, and physical kiosk frame'),
        ('20', 'Fritzing / Wokwi', 'Circuit simulator', 'Simulates schematic wiring, pin assignments, logic level shifting, and power distribution'),
        ('21', 'Hardware Mock Simulator', 'Python testing module', 'Emulates sensor data, camera frames, and serial packets for headless testing without hardware'),
    ]

    add_table_generic(
        doc,
        headers=['No.', 'Component', 'Type / License', 'Specification / Use'],
        data=software_table_data,
        col_widths=[Inches(0.45), Inches(2.0), Inches(1.55), Inches(2.5)],
        center_cols=[0]
    )

    p_purp_sw_title = doc.add_paragraph()
    p_purp_sw_title.paragraph_format.space_before = Pt(16)
    p_purp_sw_title.paragraph_format.space_after = Pt(6)
    r_pst = p_purp_sw_title.add_run('Purpose of the Major Components')
    r_pst.bold = True
    r_pst.italic = True
    r_pst.font.name = 'Times New Roman'
    r_pst.font.size = Pt(12)

    sw_purpose_paragraphs = [
        (
            'Development tools and IDEs.',
            ' The Arduino Integrated Development Environment (IDE) is used to author, compile, and upload '
            'embedded C/C++ firmware to the ESP32 microcontroller board. It provides a serial monitor and '
            'serial plotter for debugging sensor readings and calibrating the load cell and servo angles '
            '(Arduino, n.d.). Visual Studio Code (VS Code) serves as the primary development environment '
            'for the Raspberry Pi Python controller software, the computer vision pipeline, the kiosk '
            'touchscreen interface, and the remote web dashboard.'
        ),
        (
            'Programming languages and runtimes.',
            ' Python 3 serves as the core programming language on the Raspberry Pi 5. It coordinates '
            'the finite state machine, captures frames from the camera, executes machine learning inference, '
            'reads barcode scanner input, communicates over serial with the ESP32, formats receipt printing, '
            'and synchronizes transactions with the cloud database (Python Software Foundation, n.d.). '
            'C/C++ runs directly on the ESP32 microcontroller to execute deterministic, real-time tasks '
            'including reading digital and analog sensors (HX711 load cell, E18-D80NK infrared sensor, '
            'and JSN-SR04T ultrasonic sensor) and driving the 50 Hz PWM signal for the sorting servo motor. '
            'JavaScript, HTML5, and CSS3 are utilized to build both the on-machine touchscreen kiosk interface '
            'and the Barangay Admin Dashboard, ensuring a responsive and visually dynamic presentation '
            'for citizens and administrators. Structured Query Language (SQL) defines the relational schema, '
            'constraints, stored procedures, and analytical aggregation queries within the PostgreSQL database.'
        ),
        (
            'Operating system.',
            ' Raspberry Pi OS (64-bit) serves as the host operating system for the Raspberry Pi 5. Based '
            'on Debian Linux, it provides a stable multi-threaded environment capable of hosting background '
            'system services, managing USB peripherals, and running hardware-accelerated graphics for the '
            'kiosk touchscreen display (Raspberry Pi Ltd, n.d.).'
        ),
        (
            'Computer vision and machine learning.',
            ' Ultralytics YOLOv8 (specifically the lightweight YOLOv8n-cls classification architecture) '
            'is trained to inspect inserted containers and categorize them into small PET (250–350 ml), '
            'medium PET (500–600 ml), large PET (1.0–1.5 L), and non-PET objects (Jocher et al., 2023). '
            'To maximize execution efficiency on embedded hardware, the trained PyTorch model is converted '
            'to the Open Neural Network Exchange (ONNX) format. ONNX Runtime executes the model on the '
            'quad-core ARM Cortex-A76 processor of the Raspberry Pi 5, achieving inference latencies '
            'between 20 and 30 ms per frame without requiring an external graphics processing unit '
            '(Microsoft, n.d.). OpenCV (Open Source Computer Vision Library) is employed to acquire '
            'video frames from the camera, crop the bottle cradle region of interest, resize inputs to '
            'the expected model dimensions, and apply color space conversions (Bradski, 2000).'
        ),
        (
            'Database and data management.',
            ' Supabase provides the centralized cloud database infrastructure powered by PostgreSQL. '
            'It stores resident account profiles associated with QCitizen ID barcode hashes, user point '
            'balances, comprehensive transaction ledgers, and machine telemetry logs (Supabase, n.d.). '
            'To safeguard system reliability against localized internet outages at MATA Compound, an '
            'embedded SQLite database runs locally on the Raspberry Pi 5. Transactions occurring during '
            'network downtime are cached locally and synchronized with Supabase once internet access '
            'is re-established.'
        ),
        (
            'Web applications and user interfaces.',
            ' The On-Machine Kiosk Web Application functions as the primary human-machine interface '
            '(HMI) on the kiosk touchscreen. It provides visual instructions, guides residents through '
            'scanning their QCitizen ID, shows real-time bottle acceptance animations, and displays '
            'earned points. The Barangay Admin Dashboard is a responsive web application designed for '
            'Barangay Culiat officials and waste management supervisors. It presents real-time data '
            'visualizers indicating bin fill levels, cumulative plastic weight collected, citizen '
            'incentive distributions, and preventive maintenance notifications.'
        ),
        (
            'IoT communication and cloud services.',
            ' The Raspberry Pi 5 and ESP32 exchange structured JSON command and telemetry packets '
            'over a USB UART serial connection at 115,200 baud using the PySerial and ArduinoJson '
            'libraries (Benoit, n.d.). Local WebSockets maintain zero-latency state synchronization '
            'between the Python backend and the browser-based kiosk interface. Supabase Realtime '
            'utilizes PostgreSQL Change Data Capture (CDC) to push bin level and transaction updates '
            'to the web dashboard instantly. The Semaphore SMS API is integrated into the backend to '
            'send automated SMS notifications to designated barangay waste collection personnel when '
            'the ultrasonic sensor detects that the internal storage bin has reached 85% and 100% '
            'capacity (Semaphore, n.d.).'
        ),
        (
            'Simulation, CAD, and testing tools.',
            ' Autodesk Fusion 360 is utilized to create three-dimensional parametric models of the '
            'physical vending machine enclosure, the 3D-printable bottle cradle, servo mounting brackets, '
            'and the two-way diverter chute (Autodesk, n.d.). Fritzing and Wokwi are used to draft '
            'electrical schematics, plan GPIO pin assignments, and simulate logic level shifting between '
            '5 V sensors and the 3.3 V ESP32. A software-based Hardware Mock Simulator module built '
            'with Python allows full testing of the state machine, user interfaces, and database '
            'integrations on development laptops prior to physical assembly.'
        )
    ]

    for lead, body in sw_purpose_paragraphs:
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Inches(0.5)
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing = 1.35
        p.paragraph_format.space_after = Pt(8)
        r_lead = p.add_run(lead)
        r_lead.bold = True
        r_lead.font.name = 'Times New Roman'
        r_body = p.add_run(body)
        r_body.font.name = 'Times New Roman'

    # =========================================================================
    # SECTION: COMBINED REFERENCES
    # =========================================================================
    doc.add_page_break()

    p_ref_title = doc.add_paragraph()
    p_ref_title.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_ref_title.paragraph_format.space_before = Pt(12)
    p_ref_title.paragraph_format.space_after = Pt(14)
    r_rt = p_ref_title.add_run('References')
    r_rt.bold = True
    r_rt.font.name = 'Times New Roman'
    r_rt.font.size = Pt(12)

    references = [
        "Arduino. (n.d.). Arduino IDE 2.0 [Software]. https://www.arduino.cc/en/software",
        "Autodesk. (n.d.). Fusion 360 [CAD software]. https://www.autodesk.com/products/fusion-360/",
        "Avia Semiconductor. (n.d.). HX711: 24-bit analog-to-digital converter (ADC) for weigh scales (Version 2.0) [Data sheet]. https://cdn.sparkfun.com/datasheets/Sensors/ForceFlex/hx711_english.pdf",
        "Benoit, B. (n.d.). ArduinoJson: Efficient JSON library for embedded C++ (Version 6.x) [Software library]. https://arduinojson.org/",
        "Bradski, G. (2000). The OpenCV Library. Dr. Dobb's Journal of Software Tools. https://opencv.org/",
        "ElecFreaks. (n.d.). Ultrasonic ranging module HC-SR04 [Data sheet]. https://cse.unl.edu/~jfalkinburg/cse_courses/2019/236/HC-SR04.pdf",
        "Espressif Systems. (n.d.). ESP32 series datasheet (Version 3.8) [Data sheet]. https://www.espressif.com/en/support/download/documents",
        "Jocher, G., Chaurasia, A., & Qiu, J. (2023). Ultralytics YOLOv8 (Version 8.0.0) [Software]. https://github.com/ultralytics/ultralytics",
        "Microsoft. (n.d.). ONNX Runtime: Cross-platform, high performance ML inferencing and training accelerator [Software]. https://onnxruntime.ai/",
        "Python Software Foundation. (n.d.). Python language reference (Version 3.10) [Software]. https://www.python.org/",
        "Raspberry Pi Ltd. (n.d.). Raspberry Pi 5 [Product page]. https://www.raspberrypi.com/products/raspberry-pi-5/",
        "Raspberry Pi Ltd. (n.d.). Raspberry Pi OS [Operating system]. https://www.raspberrypi.com/software/",
        "Semaphore. (n.d.). Semaphore SMS API documentation [API service]. https://semaphore.co/docs",
        "STMicroelectronics. (n.d.). L298: Dual full bridge driver [Product page]. https://www.st.com/en/motor-drivers/l298.html",
        "Supabase. (n.d.). Supabase: The open source Firebase alternative [Platform]. https://supabase.com/docs"
    ]

    for ref in references:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.5)
        p.paragraph_format.first_line_indent = Inches(-0.5)
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
        r = p.add_run(ref)
        r.font.name = 'Times New Roman'
        r.font.size = Pt(11)

    doc.save(filename)
    print(f"Saved: {filename}")

if __name__ == '__main__':
    import os
    out_dir = os.path.dirname(os.path.abspath(__file__))
    build_combined_hardware_pricing_only(os.path.join(out_dir, 'JunkVend_Chapter5_Hardware_and_Software_Requirements.docx'))
    build_combined_hardware_pricing_only(os.path.join(out_dir, 'JunkVend_5.1_5.2_Hardware_and_Software_Manuales-Robles.docx'))
