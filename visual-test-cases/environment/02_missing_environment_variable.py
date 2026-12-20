import os


name = "AICODINGMENTOR_VISUAL_TEST_REQUIRED"
os.environ.pop(name, None)
value = os.environ[name]
print(value)