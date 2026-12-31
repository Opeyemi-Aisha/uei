# UEI with its engineering programs. Everything runs on the web host, nothing on anyone's own computer.
# DWSIM is added when the build argument DWSIM is "yes". It needs a host with at least 2 GB of memory.
ARG DWSIM=no
FROM ubuntu:24.04 AS dwsim-no
RUN mkdir -p /opt/dwsim-mcp
FROM ghcr.io/danwbr/dwsim-mcp:11.0 AS dwsim-yes
FROM dwsim-${DWSIM} AS dwsim

FROM ubuntu:24.04
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 python3-venv ca-certificates calculix-ccx gmsh python3-gmsh openfoam ngspice libseccomp2 \
 && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv --system-site-packages /opt/uei \
 && /opt/uei/bin/pip install --no-cache-dir numpy==2.4.6 scipy==1.18.1 sympy==1.14.0 cantera==3.2.0 CoolProp==8.1.0 pyseccomp==0.1.2 ht==1.2.0 fluids==1.3.1 ezdxf==1.4.5 \
      chemicals==1.5.2 thermo==0.6.1 control==0.10.2 pandapower==3.5.6 pandas==2.3.3 sectionproperties==3.10.2
# EPANET comes ready-made for Intel and AMD. For ARM chips it is built here, and left out if that fails.
RUN if [ "$(dpkg --print-architecture)" = amd64 ]; then /opt/uei/bin/pip install --no-cache-dir owa-epanet==2.3.5; \
    else apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends build-essential cmake swig python3-dev \
      && (/opt/uei/bin/pip install --no-cache-dir owa-epanet==2.3.5 || echo "EPANET is left out on this machine") \
      && apt-get purge -y build-essential cmake swig python3-dev && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*; fi
COPY --from=dwsim /opt/dwsim-mcp /opt/dwsim-mcp
RUN if [ -e /opt/dwsim-mcp/dwsim-mcp ]; then apt-get update && apt-get install -y --no-install-recommends libicu74 libfontconfig1 && rm -rf /var/lib/apt/lists/*; fi
WORKDIR /app
COPY server.py arrange.py editing.py proof.py reader.txt connect.py connections.json prompt.txt nucle.txt checker.txt ./
COPY sandbox sandbox
COPY tests tests
COPY web web
RUN /opt/uei/bin/python -m compileall -q sandbox && chmod -R a+rX /app && /opt/uei/bin/python server.py --find
EXPOSE 8080
CMD ["/opt/uei/bin/python", "server.py"]
