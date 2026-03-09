from mfrc522 import SimpleMFRC522
import RPi.GPIO as GPIO

reader = SimpleMFRC522()
while (True):
    try:
        print("Hold an RFID tag near the reader...")
        id, text = reader.read()
        print("ID:", id)
        print("Text:", text)

    except KeyboardInterrupt:
        print("\nExiting...")

    finally:
        GPIO.cleanup()
# Here is s change

