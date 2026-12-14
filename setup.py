#!/usr/bin/env python3
"""
Setup script for Research Paper Analyser.
"""
from setuptools import setup, find_packages

with open("backend/requirements.txt") as f:
    requirements = [line.strip() for line in f if line.strip() and not line.startswith("#")]

setup(
    name="research-paper-analyser",
    version="0.1.0",
    description="Research Paper Analyser - Multi-paper analysis with citation-grounded precision",
    author="Scholar Press",
    packages=find_packages(where="backend"),
    package_dir={"": "backend"},
    python_requires=">=3.10",
    install_requires=requirements,
    entry_points={
        "console_scripts": [
            "rpa-backend=main:app",
        ],
    },
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Science/Research",
        "License :: OSI Approved :: Apache Software License",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
    ],
)