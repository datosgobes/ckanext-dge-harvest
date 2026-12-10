# Copyright (C) 2026 Entidad Pública Empresarial Red.es
#
# This file is part of "dge-harvest (datos.gob.es)".
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

#!/usr/bin/env python
# -*- coding: 850 -*-
# -*- coding: utf-8 -*-

import logging
from functools import wraps
import inspect
import time

def log_execution(level=logging.DEBUG):
    """Generate a decorator to register input and output of methods."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            logger = logging.getLogger(func.__module__)
            max_len = 200
            def truncate(value):
                value = str(value)
                return value[:max_len] + "...[TRUNCATE]" if len(value) > max_len else value

            def safe_str(value):
                try:
                    if value is None:
                        return "None"
                    if isinstance(value, (tuple, list)):
                        if not value:
                            return f"{type(value).__name__}(total=0, shown=0, omitted=0, items=[])"
                        total = len(value)
                        shown = list(value) if total < 10 else list(value[:5]) + [value[-1]]
                        items = ", ".join(safe_str(item) for item in shown)
                        omitted = total - len(shown)
                        return (
                            f"{type(value).__name__}(total={total}, "
                            f"shown={len(shown)}, omitted={omitted}, items=[{items}])"
                        )
                    if isinstance(value, dict):
                        total = len(value)
                        entries = list(value.items()) if total < 10 else list(value.items())[:5] + [next(reversed(value.items()))]
                        items = ", ".join(
                            f"{truncate(key)}={safe_str(item)}" for key, item in entries
                        )
                        omitted = total - len(entries)
                        return (
                            f"dict(total={total}, shown={len(entries)}, "
                            f"omitted={omitted}, items=[{items}])"
                        )
                    if isinstance(value, (str, int, float, bool)):
                        return truncate(value)
                    if hasattr(value, 'id') or hasattr(value, 'guid'):
                        identifiers = []
                        for name in ('id', 'guid'):
                            identifier = getattr(value, name, None)
                            if identifier is not None:
                                identifiers.append(f"{name}={truncate(identifier)}")
                        return f"{type(value).__name__}({', '.join(identifiers)})"
                    return type(value).__name__
                except Exception as e:
                    logger.warning(f"Error processing log value: {type(e).__name__} - {e}")
                    return "[ERROR to process value]"

            # Get context info
            cls_name = None
            if args and hasattr(args[0], '__class__'):  # First arg is 'self'
                cls_name = args[0].__class__.__name__

            # Inspect params' names
            sig = inspect.signature(func)
            param_names = list(sig.parameters.keys())
            
            # Delete 'self' param and its value if is a class method
            aux_args = args
            if param_names and param_names[0] == 'self':
                param_names.pop(0) 
                aux_args = args[1:]
            else:
                cls_name = None

            prefix = f"{'[' + cls_name + ']' if cls_name else ''}[{func.__name__}]"
            if logger.isEnabledFor(level):
                named_args = {name: safe_str(value) for name, value in zip(param_names, aux_args)}
                if "args" in param_names:
                    named_args["args"] = f"*args={safe_str(aux_args)}"
                named_kwargs = {k: safe_str(v) for k, v in kwargs.items()}
                logger.log(level, f"{prefix} Starting the method: args={named_args}, kwargs={named_kwargs}")

            # Run method
            ini = time.time()
            result = func(*args, **kwargs)
            end = time.time()

            if logger.isEnabledFor(level):
                logger.log(
                    level,
                    f"{prefix} Ending the method in {end-ini} seconds with result={safe_str(result)}"
                )
            return result
        return wrapper
    return decorator

# Debug decorator
log_debug = log_execution(level = logging.DEBUG)

# Info decorator
log_info = log_execution(level = logging.INFO)
