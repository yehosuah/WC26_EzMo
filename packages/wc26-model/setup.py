from setuptools import find_packages, setup


setup(
    name="wc26-model",
    version="0.1.0",
    package_dir={"": "src"},
    packages=find_packages("src"),
    install_requires=["pyarrow>=15.0.0"],
)

