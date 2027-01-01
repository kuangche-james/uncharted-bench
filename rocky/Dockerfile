# The M0-B runtime: Rocky Linux 10, Python 3.14 and the packages in uv.lock.
FROM astral/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM rockylinux/rockylinux:10@sha256:d24beedc58f79b9e0e9289fedaa4fcbcbe692b1438883a86f177fd7c51053ca8
COPY --from=uv /uv /usr/local/bin/uv

# Rocky 10 ships Python 3.12, so uv installs the 3.14 release that .python-version names.
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_PROJECT_ENVIRONMENT=/opt/venv UV_LINK_MODE=copy UV_NO_CACHE=1
WORKDIR /bench
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --managed-python --no-dev --group notebooks --group pricing

COPY rocky/check.py rocky/check.py
RUN useradd --create-home bench
USER bench
ENTRYPOINT ["/opt/venv/bin/python", "rocky/check.py"]
