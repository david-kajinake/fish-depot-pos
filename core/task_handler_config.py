"""
Decide which Background task handler is used by default.
"""
from api import tasks
from celery import shared_task
from django_q.tasks import async_task

SUPPORTED_BACKGROUND_TASKS_EXECUTORS= ["celery", "django_q2"] 
PREFERRED_EXECUTOR= 'django_q2' #Django Q2 is chosen over celery by default.If you want to choose celery you have to manually set executor='celery' when calling the fucntion run_background_task() 


class ExecutorNotFoundError(Exception):
      "This error should be raised in case the background tas ]k executor set to run tasks is not included in SUPPORTED_BACKGROUND_TASKS_EXECUTORS"
      pass
      #The end of the class




def run_background_task(task_name, executor= None, *args, **kwargs):
        if executor is None:
              executor= PREFERRED_EXECUTOR

        executor_normalized= executor.lower()
        #In case the default executor is not selected, check if the selected one is supported
        if executor_normalized not in SUPPORTED_BACKGROUND_TASKS_EXECUTORS:
            supported = ", ".join(SUPPORTED_BACKGROUND_TASKS_EXECUTORS)
            raise ExecutorNotFoundError(
                  f"The background task executor '{executor}' is not supported. Choose between: {supported}"
            )

        #If the task is passed in a function. eg: send_statement()
        if callable(task_name):
            task_func = task_name
            task_path = f"{task_func.__module__}.{task_func.__name__}"

        #If the task is passed in as a raw text. eg: "send_statement"
        else:
            task_func = getattr(tasks, task_name)
            task_path = f"api.tasks.{task_name}"


        if executor_normalized == "django_q2":
            return async_task(task_path, *args, **kwargs)

        elif executor_normalized == "celery":
            return task_func.delay(*args, **kwargs)









        