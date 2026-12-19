# Container image for the processing Lambdas (needs ffmpeg + Strands).
FROM public.ecr.aws/lambda/python:3.12
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY andaaz/ ${LAMBDA_TASK_ROOT}/andaaz/
# Each function overrides this in template.yaml (ImageConfig.Command)
CMD ["andaaz.worker.process_handler"]
