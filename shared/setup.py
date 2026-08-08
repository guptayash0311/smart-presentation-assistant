from setuptools import find_packages, setup

setup(
    name="poised-shared",
    version="0.1.0",
    packages=find_packages(),
    install_requires=[
        "pydantic>=2.0",
        "pydantic-settings>=2.0",
        "pymongo>=4.6",
        "redis>=5.0",
    ],
)
