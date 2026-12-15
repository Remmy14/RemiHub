"""Export the pinned QA qualification requirements into a disposable directory."""

import argparse
from pathlib import Path

LOCKS = {
    'requirements-qa-runtime.lock': b'annotated-types==0.7.0\nanyio==4.9.0\nasyncpg==0.31.0\nattrs==25.3.0\nbeautifulsoup4==4.14.3\nblinker==1.9.0\nbs4==0.0.2\nCacheControl==0.14.4\ncachetools==5.5.2\ncertifi==2025.4.26\ncffi==2.0.0\ncharset-normalizer==3.4.2\nclick==8.1.8\ncolorama==0.4.6\ncontourpy==1.3.2\ncryptography==46.0.0\ncurl_cffi==0.15.0\ncycler==0.12.1\nfastapi==0.115.12\nfirebase_admin==7.5.0\nFlask==3.1.3\nfonttools==4.57.0\ngarminconnect==0.3.11\ngoogle-api-core==2.30.3\ngoogle-auth==2.39.0\ngoogle-auth-oauthlib==1.2.2\ngoogle-cloud-core==2.6.0\ngoogle-cloud-firestore==2.28.0\ngoogle-cloud-storage==3.13.0\ngoogle-crc32c==1.8.0\ngoogle-resumable-media==2.10.0\ngoogleapis-common-protos==1.75.0\ngreenlet==3.3.1\ngrpcio==1.82.1\ngrpcio-status==1.82.1\ngspread==6.2.0\nh11==0.16.0\nh2==4.3.0\nhpack==4.2.0\nhttpcore==1.0.9\nhttplib2==0.22.0\nhttptools==0.6.4\nhttpx==0.28.1\nhyperframe==6.1.0\nidna==3.10\nitsdangerous==2.2.0\nJinja2==3.1.6\nkiwisolver==1.4.8\nmarkdown-it-py==4.3.0\nMarkupSafe==3.0.4\nmatplotlib==3.10.3\nmdurl==0.1.2\nmsgpack==1.2.1\nmultitasking==0.0.13\nnulltype==2.3.1\nnumpy==2.2.5\noauth2client==4.1.3\noauthlib==3.2.2\noutcome==1.3.0.post0\npackaging==25.0\npandas==3.0.3\npeewee==4.5.3\npillow==11.2.1\npillow_heif==1.8.1\nplaid-python==40.0.0\nplatformdirs==4.15.1\nplaywright==1.57.0\nPlexAPI==4.17.2\nproto-plus==1.28.1\nprotobuf==7.35.1\npsycopg2-binary==2.9.11\npyasn1==0.6.1\npyasn1_modules==0.4.2\npycparser==2.22\npydantic==2.11.4\npydantic_core==2.33.2\npyee==13.0.0\nPygments==2.21.0\nPyJWT==2.13.0\npyparsing==3.2.3\nPySocks==1.7.1\npython-dateutil==2.9.0.post0\npython-dotenv==1.1.0\npython-multipart==0.0.27\npytz==2025.2\nPyYAML==6.0.2\nredis==8.2.1\nrequests==2.34.2\nrequests-oauthlib==2.0.0\nrich==15.0.0\nrsa==4.9.1\nselenium==4.32.0\nsix==1.17.0\nsniffio==1.3.1\nsortedcontainers==2.4.0\nsoupsieve==2.8.3\nspotipy==2.26.0\nstarlette==0.46.2\ntrio==0.30.0\ntrio-websocket==0.12.2\ntyping-inspection==0.4.0\ntyping_extensions==4.13.2\nua-generator==2.1.10\nurllib3==2.4.0\nuvicorn==0.34.2\nwatchfiles==1.0.5\nwebsocket-client==1.8.0\nwebsockets==15.0.1\nWerkzeug==3.1.9\nwsproto==1.2.0\nyfinance==1.5.1\n',
    'requirements-qa-test.lock': b'-r requirements-qa-runtime.lock\n# Isolated QA test tools for Python 3.12.\n# Install alongside requirements-qa-runtime.lock in a development environment.\n# The trusted validator provisions its own protected copy of these dependencies.\npytest==8.4.2\niniconfig==2.1.0\npackaging==25.0\npluggy==1.6.0\nPygments==2.21.0\n',
}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    for name, contents in LOCKS.items():
        (args.directory / name).write_bytes(contents)


if __name__ == "__main__":
    main()
