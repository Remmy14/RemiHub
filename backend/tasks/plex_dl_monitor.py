# Python Imports
from datetime import datetime
import errno
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from random import randint
import re
import shutil
import sys
import tempfile
import threading
import time

# 3rd Party Imports
from plexapi.server import PlexServer

# Local Imports
sys.path.append('M:/Q_Drive/Projects/RemiHub/')
from backend.config import load_application_config
from backend.core.runtime_paths import ensure_log_directory
from backend.database.database import PoolAcquisitionTimeout
from backend.services import plex_service

# ----------------------
# Configure Logging
# ----------------------
logger = logging.getLogger('PlexMonitor')
logger.setLevel(logging.INFO)

LOG_DIR = ensure_log_directory()
log_handler = RotatingFileHandler(LOG_DIR / 'plex_dl_monitor.log', maxBytes=1_000_000, backupCount=3)
formatter = logging.Formatter('%(asctime)s %(levelname)s: %(message)s')
log_handler.setFormatter(formatter)
logger.addHandler(log_handler)

# Configure paths
BASE_DIR = Path(__file__).resolve().parent.parent.parent  # /opt/remihub


class MoveFailure(OSError):
    """A move failed; leave its source in staging for a later retry."""


class UnchangedConflict(Exception):
    """The same occupied destination was already reported."""


class AlreadyCompleted(Exception):
    """A previously placed file needs no further transition."""


class SourceRetained(Exception):
    """Placement succeeded, but the original staging path could not be retired."""


class PlacementRetained(SourceRetained):
    """A newly placed file needs a Plex scan, with its staging source retained."""


class TrackingFailure(RuntimeError):
    """Persistence is unavailable; do not move an untracked file."""


def _record(source, state, **kwargs):
    try:
        return plex_service.record_file_state(source, state, **kwargs)
    except Exception as exc:
        raise TrackingFailure(str(exc)) from exc


def _record_failure(source, exc):
    try:
        plex_service.record_file_state(source, 'failed', error=str(exc))
    except Exception:
        logger.exception('Unable to record processing failure for %s', source)


def get_new_downloads(src, dest, library, failures=None):
    # Check for a "maintenance" flag
    if os.path.exists(BASE_DIR / 'maintenance.flg'):
        return False

    # Build paths
    # download_dir = f"{src}/{library}/"
    download_dir = src

    # Get our files
    files = os.listdir(download_dir)
    ignores = ['part', 'encrypted', 'rar', 'zip']

    # Keep track of new files
    new_files = False

    for file in files:
        if file.startswith('.plex-source-') and os.path.isdir(os.path.join(download_dir, file)):
            continue
        enc_file = f'{download_dir}/{file}.encrypted'
        if any(file.endswith(s) for s in ignores):
            continue
        elif os.path.exists(enc_file):
            # The file is still being decrypted
            continue
        elif os.path.isdir(os.path.join(download_dir, file)):
            # We are in a folder, process that folder first
            sub_dir = f'{download_dir}/{file}/'
            new_files = get_new_downloads(src=sub_dir, dest=dest, library=library,
                                          failures=failures) or new_files
            # Next, check if it's empty and delete it
            lingerers = os.listdir(sub_dir)
            if len(lingerers) == 0:
                logger.info(f'Subdir {sub_dir} is empty, removing tree')
                try:
                    shutil.rmtree(sub_dir)
                except Exception as e:
                    logger.error(f'Error: {e}')

            # This was a directory, move on to the next
            continue

        # We have a new download that needs processed
        logger.info(f"Migrating {library}: {file}")
        src_path = os.path.join(f'{download_dir}/{file}')
        try:
            if library == 'TV':
                moved = process_tv(item_path=src_path, dest=dest)
                new_files = bool(moved) or new_files
            elif library == 'Movies':
                moved = process_movie(item_path=src_path, dest=dest)
                new_files = bool(moved) or new_files
            else:
                logger.error(f'Illegal library: {library}')
                raise ValueError(f'Illegal library: {library}')
            if not moved:
                raise ValueError('Media naming did not produce a destination')
            _record(src_path, 'completed', destination=moved)
        except PlacementRetained:
            new_files = True
            continue
        except (UnchangedConflict, AlreadyCompleted, SourceRetained):
            continue
        except TrackingFailure as e:
            logger.error('Processing tracking failed for %s: %s', src_path, e)
            if failures is not None:
                failures.append('tracking')
        except MoveFailure as e:
            logger.error('Move failed for %s: %s', src_path, e)
            _record_failure(src_path, e)
            if failures is not None:
                failures.append('move')
        except Exception as e:
            logger.error(f'Error Processing Item: {e}')
            _record_failure(src_path, e)
            quarantine_item(src_path)
            if failures is not None:
                failures.append('processing')

    # Return whether or not we had files to move
    return new_files

def process_movie(item_path, dest):
    new_item = item_path.split('/')[-1].upper()
    try:
        year = re.search('\\d{4}', new_item).group()
    except:
        logger.info(f'No year found for {new_item}')
        return

    # Get the file extension and save it for later
    # extension = new_item[-3:].lower()
    extension = os.path.splitext(item_path)[1].lstrip('.').lower()

    name = new_item.split(year)[0].replace('.', ' ').strip()
    new_name = f'{name.title()} ({year}).{extension}'
    return move_file(source=item_path, dest=dest, new_name=new_name, library='Movies')

def process_tv(item_path, dest):
    # We need to get the series name
    # We will split on the season/episode number, hopefully it's in a standard format
    new_item = item_path.split('/')[-1].upper()
    new_item = new_item.replace('.', ' ')
    info = re.search(
        r'S(?P<season>\d{1,2})E(?P<episode>\d{1,2})(?:-E(?P<end>\d{1,2}))?',
        new_item,
    )
    episode_end = None

    if not info:
        try:
            info = re.search('EP\\d{1,2}', new_item)

            info = info.group()
            season = 1
            episode = int(info.strip('EP'))
        except:
            info = None

        if not info:
            try:
                info = re.search('\\d{1}X\\d{1,2}', new_item)
                info = info.group()
                season = int(info.split('X')[0])
                episode = int(info.split('X')[1])
            except:
                info = None
    else:
        season = int(info.group('season'))
        episode = int(info.group('episode'))
        if info.group('end') is not None:
            episode_end = int(info.group('end'))
        info = info.group()
    series = new_item.split(info)[0].replace('-', '').strip().title()
    extra = new_item.split(info)[1].replace('-', '').replace('(', '').replace(')', '')

    # Special cases on Names
    if series.upper() == 'MXC':
        series = 'MXC Most Extreme Elimination Challenge'

    # Special Cases:
    if ' Ii ' in series:
        series = series.replace(' Ii ', ' II ')
    elif ' Iii ' in series:
        series = series.replace(' Iii ', ' Iii ')
    if 'Bbc' in series:
        series = series.replace('Bbc', 'BBC')

    # Get the file extension and save it for late
    extension = new_item[-3:].lower()

    # Find the resolution if there is one
    try:
        res = re.search('\\d{3,4}P', extra).group()
    except Exception as e:
        logger.info(f"Error getting year for Show: {item_path}\n{e}")
        res = None

    # Grab everything before the resolution
    if res:
        ep_name = extra.split(res)[0].strip().title()
        ep_name = f' - {ep_name}'
    else:
        ep_name = ''

    # Now that we have our bits, start processing
    try:
        #year = re.search('\\d{2,4}', series).group()
        year = re.search('\\d{4}', series).group()
    except:
        year = None

    episode_range = f'-E{episode_end:02d}' if episode_end is not None else ''

    if year:
        series = series.split(year)[0].replace('(', '').replace(')', '').strip()

        new_name = f'{series} ({year}) - S{season:02d}E{episode:02d}{episode_range}{ep_name}.{extension}'
    else:
        new_name = f'{series} - S{season:02d}E{episode:02d}{episode_range}{ep_name}.{extension}'

    return move_file(
        source=item_path,
        dest=dest,
        new_name=new_name,
        library='TV',
        series=series,
        season=season
    )

def quarantine_item(item_path):
    '''
    Will quarantine an item that has caused the naming convention to fail for any reason
    :param item_path:
    :return:
    '''
    logger.info(f'Quarantining Item: {item_path}')
    try:
        dest = '/srv/remihub/Quarantined/'

        if not os.path.exists(dest):
            os.makedirs(dest)

        shutil.move(item_path, dest)
    except Exception as e:
        logger.error(f'Error on Quarantine Item: {e}')

def move_file(source, dest, new_name, library, series=None, season=None):
    # If we are running a TV show, we need to check if the show/season dirs exist
    if library == "TV":
        # No pre-existing destination exists, we need to create one
        dest = f'{dest}/{library}/{new_name.split('-')[0].strip()}'
        dest = os.path.join(dest, f'Season {season:02d}')
        if os.path.exists(dest):
            pass
        else:
            logger.info(f'No Season Dir Found for {dest}')
            os.makedirs(dest)

    # Process Movies:
    elif library == 'Movies':
        dest = f'{dest}/Movies/'

    # Append our pre-calculated new name to the destination directory
    dest = f'{dest}/{new_name}'
    logger.info(f'Moving {source} ==> {dest}')
    if os.path.lexists(dest):
        if _same_file(source, dest):
            raise AlreadyCompleted()
        try:
            prior = plex_service.read_destination_conflict(source)
        except Exception as exc:
            raise TrackingFailure(str(exc)) from exc
        if prior and prior['destination'] == dest and isinstance(prior['snapshot'], dict) and prior['snapshot'].get('placement_receipt'):
            snapshot = prior['snapshot']
            try:
                if snapshot['source'] == _file_identity(source) and snapshot['destination'] == _file_identity(dest):
                    raise SourceRetained()
            except OSError as exc:
                raise MoveFailure(f'Placement receipt state changed: {dest}') from exc
        _record_destination_conflict(source, dest)
        raise UnchangedConflict()
    size = os.path.getsize(source)
    prior = _record(source, 'queued_for_plex', source_size=size)
    if prior['completed']:
        raise AlreadyCompleted()
    _record(source, 'processing', destination=dest, source_size=size)
    try:
        source_retired = _place_without_replacement(source, dest)
    except FileExistsError:
        _record_destination_conflict(source, dest)
        raise UnchangedConflict()
    except Exception as e:
        raise MoveFailure(f'Unable to move {source} to {dest}: {e}') from e
    if not os.path.isfile(dest) or os.path.getsize(dest) != size:
        raise MoveFailure(f'Destination could not be verified: {dest}')
    if not source_retired:
        snapshot = {'placement_receipt': True, 'source': _file_identity(source),
                    'destination': _file_identity(dest)}
        _record(source, 'failed', destination=dest, source_size=size,
                error='Plex placement verified; staging source retained after removal failure',
                outcome='placement_source_retained', conflict_snapshot=snapshot)
        raise PlacementRetained()
    return dest


def _file_identity(path):
    stat = os.lstat(path)
    return [stat.st_dev, stat.st_ino, stat.st_mode, stat.st_size,
            stat.st_mtime_ns, stat.st_ctime_ns]


def _same_file(source, destination):
    try:
        left, right = os.lstat(source), os.lstat(destination)
    except OSError:
        return False
    return (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)


def _record_destination_conflict(source, destination):
    try:
        snapshot = {'source': _file_identity(source), 'destination': _file_identity(destination)}
    except OSError as exc:
        # A path changed during inspection; leave the source for another scan.
        raise MoveFailure(f'Destination state changed during inspection: {destination}') from exc
    try:
        prior = plex_service.read_destination_conflict(source)
    except Exception as exc:
        raise TrackingFailure(str(exc)) from exc
    if prior == {'destination': destination, 'snapshot': snapshot}:
        return
    _record(source, 'failed', destination=destination, source_size=snapshot['source'][3],
            error=f'Destination already exists: {destination}', outcome='destination_conflict',
            conflict_snapshot=snapshot)


def _place_without_replacement(source, destination):
    """Reserve the target exclusively; retain the source until placement verifies."""
    source_identity = _file_identity(source)
    try:
        os.link(source, destination)
        # Creating the hard link changes the source inode's ctime.
        linked_identity = _file_identity(source)
        if (linked_identity[:2] != source_identity[:2]
                or _file_identity(destination)[:2] != linked_identity[:2]):
            raise MoveFailure(f'Source changed during placement; source retained: {source}')
        source_identity = linked_identity
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        temporary = None
        temporary_identity = None
        published = False
        temporary_cleanup_uncertain = False
        try:
            with open(source, 'rb') as input_file, tempfile.NamedTemporaryFile(
                    mode='wb', dir=os.path.dirname(destination),
                    prefix=f'.{Path(destination).name}.plex-', delete=False) as output_file:
                temporary = output_file.name
                temporary_identity = (os.fstat(output_file.fileno()).st_dev,
                                      os.fstat(output_file.fileno()).st_ino)
                shutil.copyfileobj(input_file, output_file)
            current = os.lstat(temporary)
            if (current.st_dev, current.st_ino) != temporary_identity:
                raise MoveFailure(f'Temporary output changed; media retained: {temporary}')
            if (_file_identity(source) != source_identity
                    or current.st_size != source_identity[3]):
                raise MoveFailure(f'Source changed during copy: {source}')
            # shutil.move used copy2 across filesystems, including its mode and
            # other supported metadata. Restore those before publishing the copy.
            shutil.copystat(source, temporary)
            current = os.lstat(temporary)
            if (current.st_dev, current.st_ino) != temporary_identity:
                raise MoveFailure(f'Temporary output changed; media retained: {temporary}')
            # The temporary copy is complete on the target filesystem. link()
            # reserves the final name atomically and fails if another file owns it.
            os.link(temporary, destination)
            published = True
            current = os.lstat(destination)
            if (current.st_dev, current.st_ino) != temporary_identity:
                raise MoveFailure(f'Destination changed during placement; source retained: {source}')
        finally:
            if temporary and not os.path.lexists(temporary):
                temporary_cleanup_uncertain = True
            elif temporary:
                try:
                    current = os.lstat(temporary)
                    if temporary_identity and (current.st_dev, current.st_ino) == temporary_identity:
                        os.unlink(temporary)
                    else:
                        temporary_cleanup_uncertain = True
                except OSError:
                    temporary_cleanup_uncertain = True
        if published and temporary_cleanup_uncertain:
            return False
    if not os.path.isfile(destination) or os.path.getsize(destination) != source_identity[3]:
        raise MoveFailure(f'Destination could not be verified: {destination}')
    destination_identity = _file_identity(destination)
    if _file_identity(source) != source_identity:
        raise MoveFailure(f'Source changed after placement; source retained: {source}')
    try:
        holder = tempfile.mkdtemp(prefix='.plex-source-', dir=os.path.dirname(source))
    except OSError:
        return False
    held = os.path.join(holder, 'held')
    try:
        try:
            os.rename(source, held)
        except OSError:
            if _file_identity(source)[:5] != source_identity[:5]:
                raise MoveFailure(f'Source changed after placement; source retained: {source}')
            return False
        # rename() itself changes ctime; compare the remaining identity/state.
        try:
            unchanged = (_file_identity(held)[:5] == source_identity[:5]
                         and _file_identity(destination)[:5] == destination_identity[:5])
        except OSError:
            unchanged = False
        if not unchanged:
            try:
                os.link(held, source)
            except FileExistsError:
                pass
            except OSError as exc:
                raise MoveFailure(f'Source changed during placement; retained at {held}') from exc
            raise MoveFailure(f'Source or destination changed during placement; media retained: {held}')
        try:
            os.unlink(held)
        except OSError:
            try:
                os.link(held, source)
            except FileExistsError:
                pass
            except OSError as exc:
                raise MoveFailure(f'Source removal failed; media retained at {held}') from exc
            return False
        return True
    finally:
        try:
            os.rmdir(holder)
        except OSError:
            # The held file may be the only safe copy of a concurrent replacement.
            pass


def _observe(*, poll_completed=False, library_scans=0, failure_kind=None):
    try:
        plex_service.record_monitor_observation(
            poll_completed=poll_completed, library_scans=library_scans,
            failure_kind=failure_kind)
    except Exception:
        logger.exception('Unable to persist Plex worker health observation')


def _heartbeat_while_worker_runs(worker, stop):
    """Refresh liveness while the worker is busy inside a long scan or copy."""
    while not stop.wait(30):
        if not worker.is_alive():
            return
        _observe()


def main():
    from backend.services.plex_worker_mode import worker_mode

    mode = worker_mode()

    if mode == "paused":
        logger.info("Plex worker is paused")
        return

    if mode == "v2":
        from backend.tasks import plex_v2_worker

        stop_heartbeat = threading.Event()

        heartbeat = threading.Thread(
            target=_heartbeat_while_worker_runs,
            args=(
                threading.current_thread(),
                stop_heartbeat,
            ),
            daemon=True,
        )

        heartbeat.start()

        try:
            plex_v2_worker.main(_observe)
        except Exception as exc:
            logger.error(
                "Plex V2 worker stopped: %s",
                type(exc).__name__,
            )

            _observe(failure_kind="v2_startup")
            raise
        finally:
            stop_heartbeat.set()
            heartbeat.join(timeout=1)

        return

    _legacy_main()


def _legacy_main():
    logger.info(f'Starting Plex DL Monitor Service')

    # Initialize our config
    config = load_application_config()['Plex Monitor']

    download_dir = config['download_dir']
    media_root = config['media_dir']
    logger.info(f"Monitoring Downlaod Directory: {download_dir}")

    # Get an instance of our Plex server
    baseurl = config['baseurl']
    PlexToken = config['plextoken']
    logger.info("Starting Plex Server Client")
    plex = PlexServer(baseurl, PlexToken)

    # Get an object of each library
    tv = plex.library.section('TV Shows')
    movies = plex.library.section('Movies')

    stop_heartbeat = threading.Event()
    heartbeat = threading.Thread(
        target=_heartbeat_while_worker_runs,
        args=(threading.current_thread(), stop_heartbeat), daemon=True)
    heartbeat.start()
    try:
        _run_monitor_loop(download_dir, media_root, tv, movies)
    finally:
        stop_heartbeat.set()
        heartbeat.join(timeout=1)


def _run_monitor_loop(download_dir, media_root, tv, movies):
    libraries = ['TV', 'Movies']

    recovery_pending = True
    while True:
        if recovery_pending:
            try:
                plex_service.recover_processing_files()
                recovery_pending = False
            except PoolAcquisitionTimeout:
                logger.warning('Plex startup recovery will retry after database pool timeout')
                _observe(failure_kind='recovery')
                time.sleep(30)
                continue
            except Exception:
                logger.exception('Plex startup recovery failed')
                _observe(failure_kind='recovery')
                raise
        failures = []
        library_scans = 0
        try:
            plex_service.refresh_link_inventory()
        except Exception:
            logger.exception('Unable to refresh JD2 link inventory')
            failures.append('inventory')
        try:
            plex_service.retire_missing_destination_conflicts()
        except Exception:
            logger.exception('Unable to inspect destination conflicts')
            failures.append('conflict_inspection')
        try:
            for library in libraries:
                src_dir = f"{download_dir}/{library}"
                new_files = get_new_downloads(src=src_dir, dest=media_root,
                                              library=library, failures=failures)

                # Count only Plex library updates that actually completed.
                if new_files:
                    if library == 'TV':
                        tv.update()
                    elif library == 'Movies':
                        movies.update()
                    library_scans += 1
        except Exception:
            logger.exception('Plex worker scan failed')
            _observe(library_scans=library_scans, failure_kind='scan')
            raise

        _observe(poll_completed=True, library_scans=library_scans,
                 failure_kind=failures[-1] if failures else None)

        time.sleep(30)


if __name__ == '__main__':
    main()
    #process_tv('The White Princess (2017) - S01E07 - Two Kings (1080p BluRay x265 RCVR).mkv')
