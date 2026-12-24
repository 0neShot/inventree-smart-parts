import setuptools

with open("README.md", "r", encoding="utf-8") as fh:
    # PyPI has no files of the repository, so it needs full addresses of the images
    long_description = fh.read().replace(
        'src="docs/images/',
        'src="https://raw.githubusercontent.com/0neShot/inventree-smart-parts/main/docs/images/',
    )

setuptools.setup(
    name="inventree-smart-parts",
    version="1.2.0",
    author="0neShot",
    description="Intelligent inventory assistant for InvenTree that automates part creation from MPN lookup.",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/0neShot/inventree-smart-parts",
    packages=setuptools.find_namespace_packages(
        include=["inventree_smart_parts", "inventree_smart_parts.*"]
    ),
    include_package_data=True,
    install_requires=[
        "requests>=2.25.0",
        "openpyxl>=3.0.0",
    ],
    entry_points={
        "inventree_plugins": [
            "SmartPartsPlugin = inventree_smart_parts.core:SmartPartsPlugin"
        ]
    },
    license="MIT",
    classifiers=[
        "Programming Language :: Python :: 3",
        "Operating System :: OS Independent",
    ],
    python_requires=">=3.12",
)
